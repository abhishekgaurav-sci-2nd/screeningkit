"""The open-source voice pipeline for the live interview: Kokoro speaks the questions, Silero VAD + faster-whisper listen.

Switched on with VOICE_PIPELINE=open. With AI_SERVICE_URL set, the models run in the AI service and this module relays to
it; otherwise they run in this process (needs `pip install -e "./ai[voice,listen]"` on Python 3.12). When the pipeline is
off or not installed, the interview uses today's flow (browser or Polly voice, browser speech recognition).

Two small interfaces, used by api.py:
  speech.plan(text) -> [{"text", "pause_after_s", "speed"}];  speech.sentence_audio(text, i) -> WAV;  speech.clip(name) -> WAV
  await listen.relay(browser_ws, max_seconds) -> (reason, transcript): pumps the candidate's audio to the listener and its
  events back to the browser until the answer ends.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

log = logging.getLogger("screenkit")
MAX_FRAME_BYTES = 64000  # 2 s of 16 kHz PCM16 per message at most
IDLE_SECONDS = 30.0  # no audio frame for this long ends the answer


class AudioBudget:
    """Limits one listening socket: its frames, the audio it may carry (16 kHz PCM16 is 32000 bytes a second, 50% slack), the wait
    for the next frame, and the wall-clock time (the answer window plus a little). Nothing a client sends can hold it open."""

    def __init__(self, max_seconds: float) -> None:
        self.bytes_left = int(max_seconds * 32000 * 1.5) + MAX_FRAME_BYTES
        self.deadline = time.monotonic() + max_seconds + 10

    def wait(self) -> float:
        return max(0.1, min(IDLE_SECONDS, self.deadline - time.monotonic()))

    def take(self, size: int) -> bool:
        self.bytes_left -= size
        return 0 <= size <= MAX_FRAME_BYTES and self.bytes_left >= 0


# ---------------------------------------------------------------- in this process
class LocalSpeech:
    def __init__(self, voice: Any) -> None:
        self._voice = voice
        self._slots = threading.BoundedSemaphore(4)  # synthesis is CPU heavy: at most four at once in this process (the AI service has its own cap)

    def plan(self, text: str) -> List[Dict[str, Any]]:
        return [{"text": s.text, "pause_after_s": s.pause_after_s, "speed": s.speed} for s in self._voice.plan(text)]

    def sentence_audio(self, text: str, index: int) -> bytes:
        with self._slots:
            return self._voice.sentence_audio(text, index)

    def clip(self, name: str) -> bytes:
        with self._slots:
            return self._voice.clip(name)


class LocalListen:
    def __init__(self, factory: Any) -> None:
        self._factory = factory  # max_seconds -> ai.listen.session.LiveListening

    async def start(self, max_seconds: float) -> Any:
        """Everything that can fail, before the browser's socket is accepted: building the listener (loads models)."""
        return await run_in_threadpool(self._factory, max_seconds)

    async def relay(self, ws: WebSocket, max_seconds: float, handle: Any = None) -> Tuple[str, Optional[str]]:
        live = handle if handle is not None else await self.start(max_seconds)
        budget = AudioBudget(max_seconds)
        try:
            while True:
                try:
                    message = await asyncio.wait_for(ws.receive(), timeout=budget.wait())
                except asyncio.TimeoutError:  # no audio for a while, or the answer window is over
                    transcript = await run_in_threadpool(live.finish)
                    await ws.send_json({"type": "ended", "reason": "timeout", "transcript": transcript})
                    await ws.close()
                    return "timeout", transcript
                if message.get("type") == "websocket.disconnect":
                    return "disconnected", await run_in_threadpool(live.finish)
                data = message.get("bytes")
                if data is not None:
                    if not budget.take(len(data)):
                        await ws.close(code=4413)
                        return "too_large", None
                    for event in await run_in_threadpool(live.feed, data):
                        await ws.send_json(event)
                        if event["type"] == "ended":
                            await ws.close()
                            return event["reason"], event["transcript"]
                elif '"finish"' in (message.get("text") or "")[:200]:
                    transcript = await run_in_threadpool(live.finish)
                    await ws.send_json({"type": "ended", "reason": "finished", "transcript": transcript})
                    await ws.close()
                    return "finished", transcript
        except WebSocketDisconnect:
            return "disconnected", await run_in_threadpool(live.finish)


# ---------------------------------------------------------------- in the AI service
class RemoteSpeech:
    def __init__(self, client: Any) -> None:
        self._client = client  # app.ai_client.AIServiceClient

    def plan(self, text: str) -> List[Dict[str, Any]]:
        return self._client.request("POST", "/v1/speech/plan", {"text": text}, timeout=10.0).json()["sentences"]

    def sentence_audio(self, text: str, index: int) -> bytes:
        return self._client.request("POST", "/v1/speech", {"text": text, "index": index}, timeout=30.0).content

    def clip(self, name: str) -> bytes:
        return self._client.request("GET", "/v1/speech/clip/" + name, timeout=10.0).content


class RemoteListen:
    """Relays the browser's WebSocket to the AI service's /v1/listen WebSocket, both ways."""

    def __init__(self, base_url: str, token: str) -> None:
        self._url = base_url.rstrip("/").replace("https://", "wss://").replace("http://", "ws://") + "/v1/listen"
        self._headers = {"Authorization": "Bearer " + token} if token else {}

    async def start(self, max_seconds: float) -> Any:
        """Open the connection to the AI service BEFORE the browser's socket is accepted. If the service is busy or down this raises,
        the browser's handshake is refused, and the browser falls back to its own speech recognition (no empty answer)."""
        from websockets.asyncio.client import connect
        return await connect("%s?max_seconds=%d" % (self._url, int(max_seconds)), additional_headers=self._headers,
                             max_size=2 ** 20, open_timeout=10)

    async def relay(self, ws: WebSocket, max_seconds: float, handle: Any = None) -> Tuple[str, Optional[str]]:
        result: Dict[str, Any] = {"reason": "disconnected", "transcript": None}
        upstream_conn = handle if handle is not None else await self.start(max_seconds)
        async with upstream_conn as upstream:

            async def browser_to_service():
                budget = AudioBudget(max_seconds)
                while True:
                    try:
                        message = await asyncio.wait_for(ws.receive(), timeout=budget.wait())
                    except asyncio.TimeoutError:
                        await upstream.send(json.dumps({"type": "finish"}))  # the service answers with the transcript so far
                        return
                    if message.get("type") == "websocket.disconnect":
                        await upstream.send(json.dumps({"type": "finish"}))
                        return
                    if message.get("bytes") is not None:
                        if not budget.take(len(message["bytes"])):
                            await upstream.send(json.dumps({"type": "finish"}))
                            return
                        await upstream.send(message["bytes"])
                    elif message.get("text"):
                        await upstream.send(message["text"][:200])

            async def service_to_browser():
                async for raw in upstream:
                    event = json.loads(raw)
                    try:
                        await ws.send_json(event)
                    except Exception:
                        pass  # the browser left; keep reading so the transcript is still saved
                    if event.get("type") == "ended":
                        result.update(reason=event.get("reason", "ended"), transcript=event.get("transcript", ""))
                        return

            sender = asyncio.create_task(browser_to_service())
            try:
                await service_to_browser()
            finally:
                sender.cancel()
        try:
            await ws.close()
        except Exception:
            pass
        return result["reason"], result["transcript"]


# ---------------------------------------------------------------- wiring
def build_voice_pipeline(cfg: Any, demo: bool, client: Any = None) -> Tuple[Any, Any]:
    """(speech, listen), or (None, None) when the pipeline is off, not installed, or in the demo sandbox."""
    if demo or getattr(cfg, "voice_pipeline", "browser") != "open":
        return None, None
    if client is not None:
        return RemoteSpeech(client), RemoteListen(cfg.ai_service_url, cfg.ai_service_token)
    try:
        from ai.service.app import _default_listener_factory, _default_tts
        from ai.shared.config import AISettings
        settings = AISettings.from_env()
        voice, factory = _default_tts(settings), _default_listener_factory(settings)
    except Exception as exc:
        log.warning("Open voice pipeline not available in this process (%s); using the browser voice", type(exc).__name__)
        return None, None
    if voice is None or factory is None:
        log.warning("VOICE_PIPELINE=open but Kokoro, Silero or faster-whisper is not installed here; using the browser voice")
        return None, None
    return LocalSpeech(voice), LocalListen(factory)


# ---------------------------------------------------------------- second speaker (pyannote), after an answer is saved
class LocalSpeakers:
    def __init__(self, check: Any) -> None:
        self._check = check

    def count(self, audio: bytes) -> int:
        return int(self.details(audio)["speakers"])

    def details(self, audio: bytes) -> Dict[str, Any]:
        """{"speakers": n, "talk_seconds": [...], "min_seconds": 1.5}: how long each voice talked, for the voice test page and the reviewer.
        The recording goes to ffmpeg in memory; nothing is written to disk."""
        from ai.speakers.second_speaker import MIN_SECONDS_PER_SPEAKER
        seconds = self._check.talk_seconds(bytes(audio))
        return {"speakers": sum(1 for t in seconds if t >= MIN_SECONDS_PER_SPEAKER),
                "talk_seconds": [round(t, 1) for t in seconds], "min_seconds": MIN_SECONDS_PER_SPEAKER}


class RemoteSpeakers:
    def __init__(self, client: Any) -> None:
        self._client = client

    def count(self, audio: bytes) -> int:
        return int(self.details(audio)["speakers"])

    def details(self, audio: bytes) -> Dict[str, Any]:
        return self._client.post_bytes("/v1/speakers", audio, timeout=300.0).json()


def build_speakers(cfg: Any, demo: bool, client: Any = None) -> Any:
    """The second-speaker check, or None (the default: needs SECOND_SPEAKER_ENABLED=true and, in this process, HF_TOKEN)."""
    if demo:
        return None
    try:
        from ai.shared.config import AISettings
        settings = AISettings.from_env()
    except Exception:
        return None
    if not settings.second_speaker_enabled:
        return None
    if client is not None:
        return RemoteSpeakers(client)
    try:
        from ai.speakers.second_speaker import SecondSpeakerCheck
        check = SecondSpeakerCheck(settings)
        return LocalSpeakers(check) if check.enabled else None
    except Exception:
        return None
