"""The AI service: the ai/ features behind a small HTTP API, so the backend can call them in another process or container.

Run:   python -m ai.service --port 8100        (or: uvicorn ai.service.app:create_app --factory --port 8100)
The backend uses it when AI_SERVICE_URL is set (backend/app/ai_client.py); otherwise it imports ai/ directly.

Security, by design:
- Private: never publish this service. Only the backend should reach it (a private Docker network in production).
- Token: with AI_SERVICE_TOKEN set, every request except /health must send "Authorization: Bearer <token>".
- Limits: request bodies and every text field have a maximum size; a per-caller rate limit and a cap on parallel model
  calls stop one caller from exhausting the service or running up model costs.
- Data: callers send only what a model needs (question, rubric, answer text, role brief). Nothing here stores data, and
  the logs record only the endpoint, status, time taken and model name: never candidate text.
- Output: every model reply is parsed and checked by the feature code (ratings clamped, questions validated) before it is
  returned; the backend still verifies evidence quotes against the answer itself.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict
from typing import Any, Deque, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError

from ..answer_scoring.scorer import Scorer, get_scorer
from ..question_writer.writer import AdaptiveError, Exchange, RoleBrief, WrittenQuestion, build_writer
from ..shared.config import AISettings

log = logging.getLogger("screenkit.ai")
MAX_BODY_BYTES = 256 * 1024
VERSION = "1"


# ---------------------------------------------------------------- request and response shapes
class QuestionIn(BaseModel):
    id: str = Field(default="q", max_length=200)
    text: str = Field(min_length=1, max_length=4000)
    rubric: List[str] = Field(default_factory=list, max_length=4)


class ScoreIn(BaseModel):
    question: QuestionIn
    answer: str = Field(default="", max_length=20000)


class BriefIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    level: int = Field(ge=1, le=3)
    skills: List[str] = Field(default_factory=list, max_length=30)
    secondary_skills: List[str] = Field(default_factory=list, max_length=30)
    scenario_count: int = Field(default=3, ge=1, le=6)
    job_description: str = Field(default="", max_length=20000)
    notes: str = Field(default="", max_length=5000)

    def brief(self) -> RoleBrief:
        return RoleBrief(self.title, self.level, tuple(s[:200] for s in self.skills), self.job_description, self.notes,
                         tuple(s[:200] for s in self.secondary_skills), self.scenario_count)


class KnowledgeIn(BaseModel):
    brief: BriefIn
    mcq_count: int = Field(ge=0, le=20)
    theory_count: int = Field(ge=0, le=20)


class FirstIn(BaseModel):
    brief: BriefIn


class ExchangeIn(BaseModel):
    question: QuestionIn
    answer: str = Field(default="", max_length=20000)
    difficulty: int = Field(default=3, ge=1, le=5)


class NextIn(BaseModel):
    brief: BriefIn
    history: List[ExchangeIn] = Field(min_length=1, max_length=20)


class VoiceIn(BaseModel):
    text: str = Field(min_length=1, max_length=2900)
    voice: Optional[str] = Field(default=None, pattern=r"^[A-Za-z]{2,30}$")


class SpeechPlanIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class SpeechIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    index: int = Field(ge=0, le=50)


class FaceMatchIn(BaseModel):
    image_b64: str = Field(max_length=7_000_000)      # the camera frame (JPEG/PNG, base64)
    reference_b64: str = Field(max_length=7_000_000)  # the reference photo taken at setup, or an ID photo


class TranscribeIn(BaseModel):
    session_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    turn_index: int = Field(ge=0, le=1000)


# ---------------------------------------------------------------- protections
class RateLimiter:
    """At most `per_minute` requests per caller in any 60-second window."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, caller: str, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits[caller]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            return True


def _written(q: Any) -> Dict[str, Any]:
    d = asdict(q)
    return {k: (list(v) if isinstance(v, tuple) else v) for k, v in d.items()}


def _exchange(e: ExchangeIn) -> Exchange:
    q = WrittenQuestion(id=e.question.id, text=e.question.text, skill="general", level=1, rubric=tuple(e.question.rubric))
    return Exchange(q, e.answer, e.difficulty)


def _default_voice(settings: AISettings):
    from ..voice.polly import build_voice  # imported here: optional feature
    return build_voice(settings)


def _default_transcriber(settings: AISettings):
    if not (settings.transcribe_enabled and settings.s3_bucket):
        return None
    from ..speech_to_text.transcribe import Transcriber
    return Transcriber(settings.s3_bucket, settings.s3_prefix, settings.transcribe_language, settings.aws_region)


def _default_tts(settings: AISettings):
    try:
        from ..tts.kokoro_voice import KokoroVoice, kokoro_available
    except ImportError:  # this build does not include the open-source voice
        return None
    return KokoroVoice(settings) if kokoro_available() else None


def _default_listener_factory(settings: AISettings):
    try:
        from ..listen.vad import silero_available
        from ..listen.whisper import WhisperTranscriber, whisper_available
    except ImportError:  # this build does not include listening
        return None
    if not (silero_available() and whisper_available()):
        return None
    whisper = WhisperTranscriber(settings)  # one shared model; each answer gets its own VAD state

    def make(max_seconds: float):
        from ..listen.session import LiveListening
        from ..listen.vad import SileroVAD
        return LiveListening(SileroVAD(), whisper, settings.listen_settings(max_seconds))
    make.warm_up = lambda: whisper.model  # type: ignore[attr-defined]
    return make


def _default_face_matcher(settings: AISettings):
    """Only when FACE_MATCH_ENABLED=true (needs candidate consent and Legal approval). Loads lazily on the first match."""
    if not settings.face_match_enabled:
        return None
    try:
        from ..face_match import get_face_matcher
        return get_face_matcher(settings)
    except Exception as exc:  # also ImportError: this build does not include face match  # unknown model: stay off, say why
        log.warning("face match is off: %s", exc)
        return None


def _default_speakers(settings: AISettings):
    if not settings.second_speaker_enabled:
        return None
    try:
        from ..speakers.second_speaker import SecondSpeakerCheck
    except ImportError:  # this build does not include the second-voice check
        return None
    check = SecondSpeakerCheck(settings)
    return check if check.enabled else None


_UNSET = object()


def create_app(scorer: Optional[Scorer] = None, writer: Any = _UNSET, voice: Any = _UNSET, transcriber: Any = _UNSET,
               settings: Optional[AISettings] = None, tts: Any = _UNSET, listener_factory: Any = _UNSET,
               warm_up: bool = True, face_matcher: Any = _UNSET, speakers: Any = _UNSET) -> FastAPI:
    s = settings or AISettings.from_env()
    if not logging.getLogger().handlers and not log.handlers:  # under plain uvicorn nothing else turns the log on
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    scorer = scorer or get_scorer(s)
    writer = build_writer(settings=s) if writer is _UNSET else writer
    voice = _default_voice(s) if voice is _UNSET else voice
    transcriber = _default_transcriber(s) if transcriber is _UNSET else transcriber
    tts = _default_tts(s) if tts is _UNSET else tts
    listener_factory = _default_listener_factory(s) if listener_factory is _UNSET else listener_factory
    speakers = _default_speakers(s) if speakers is _UNSET else speakers
    face_matcher = _default_face_matcher(s) if face_matcher is _UNSET else face_matcher
    if warm_up:  # load the heavy models in the background so the first candidate does not wait
        def _warm():
            for name, step in (("voice clips", getattr(tts, "warm_up", None)), ("whisper", getattr(listener_factory, "warm_up", None))):
                if step:
                    try:
                        step()
                        log.info("ai warmed up: %s", name)
                    except Exception as exc:  # the service still answers; the first call loads it instead
                        log.warning("ai warm-up failed for %s (%s)", name, type(exc).__name__)
        threading.Thread(target=_warm, name="ai-warm-up", daemon=True).start()
    limiter = RateLimiter(s.service_rate_per_minute)
    slots = threading.BoundedSemaphore(s.service_max_concurrency)
    listens = threading.BoundedSemaphore(s.service_max_concurrency)  # live listening sockets open at once
    token = s.service_token.encode()

    # Interactive docs only when asked for (AI_SERVICE_DOCS=true, local testing). Off by default: never expose them in production.
    docs = s.service_docs
    app = FastAPI(title="Candidate screening AI service", version=VERSION, docs_url="/docs" if docs else None, redoc_url=None,
                  openapi_url="/openapi.json" if docs else None)
    bearer = HTTPBearer(auto_error=False, description="AI_SERVICE_TOKEN")  # also adds the Authorize button to /docs

    body_limits: Dict[str, int] = {"/v1/speakers": 25 * 1024 * 1024, "/v1/face/match": 14 * 1024 * 1024}  # path -> largest body in bytes; every other path gets MAX_BODY_BYTES

    class Guard:
        """Runs before FastAPI reads anything: checks the token on the API paths, then caps the request body as it arrives
        (also when there is no Content-Length, as with chunked uploads), so an unauthenticated or oversized request is
        refused without the service holding the body in memory."""

        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http":
                await self.inner(scope, receive, send)
                return
            started = time.monotonic()
            path = scope["path"]
            status = {"code": 0}

            async def send_logged(message):
                if message["type"] == "http.response.start":
                    status["code"] = message["status"]
                await send(message)

            async def refuse(code: int, reason: str):
                await JSONResponse({"detail": {"reason": reason}}, status_code=code)(scope, receive, send_logged)

            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            if token and (path.startswith("/v1/") or path == "/ready"):
                sent = headers.get("authorization", "")
                given = sent[7:].encode() if sent.lower().startswith("bearer ") else b""
                if not hmac.compare_digest(given, token):
                    await refuse(401, "unauthorized")
                    self._log(scope, status, started)
                    return
            limit = body_limits.get(path, MAX_BODY_BYTES)
            length = headers.get("content-length")
            if length is not None and length.isdigit() and int(length) > limit:
                await refuse(413, "too_large")
                self._log(scope, status, started)
                return
            if scope["method"] in ("POST", "PUT", "PATCH"):
                chunks, total = [], 0
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    total += len(message.get("body", b""))
                    if total > limit:
                        await refuse(413, "too_large")
                        self._log(scope, status, started)
                        return
                    chunks.append(message.get("body", b""))
                    if not message.get("more_body", False):
                        break
                body = b"".join(chunks)
                sent_once = {"done": False}

                async def replay():
                    if sent_once["done"]:
                        return await receive()
                    sent_once["done"] = True
                    return {"type": "http.request", "body": body, "more_body": False}

                await self.inner(scope, replay, send_logged)
            else:
                await self.inner(scope, receive, send_logged)
            self._log(scope, status, started)

        @staticmethod
        def _log(scope, status, started) -> None:
            # Metadata only: never the body, so candidate text never reaches the logs.
            log.info("ai %s %s -> %s in %.0f ms", scope["method"], scope["path"], status["code"], (time.monotonic() - started) * 1000)

    app.add_middleware(Guard)

    def caller(request: Request, credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer)) -> str:
        if token:
            given = credentials.credentials.encode() if credentials and credentials.scheme.lower() == "bearer" else b""
            if not hmac.compare_digest(given, token):
                raise HTTPException(401, {"reason": "unauthorized"})
        who = request.client.host if request.client else "unknown"
        if not limiter.allow(who):
            raise HTTPException(429, {"reason": "rate_limited"})
        return who

    class _Slot:
        """A cap on model calls running at once; waits briefly, then answers 503 instead of piling up."""

        def __enter__(self):
            if not slots.acquire(timeout=10):
                raise HTTPException(503, {"reason": "busy"})
            return self

        def __exit__(self, *exc):
            slots.release()

    scorer_meta = {"name": scorer.name, "version": scorer.version, "is_placeholder": scorer.is_placeholder}

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {"status": "ok"}

    @app.get("/ready", dependencies=[Depends(caller)])
    def ready() -> Dict[str, Any]:
        return {"service_version": VERSION, "scorer": scorer_meta, "question_writer": writer is not None,
                "voice": voice is not None, "transcribe": transcriber is not None, "auth": bool(token),
                "llm_provider": s.llm_provider, "tts": tts is not None, "listen": listener_factory is not None,
                "speakers": speakers is not None,
                "face_match": getattr(face_matcher, "name", None)}

    @app.post("/v1/score", dependencies=[Depends(caller)])
    def score(body: ScoreIn) -> Dict[str, Any]:
        q = WrittenQuestion(id=body.question.id, text=body.question.text, skill="general", level=1, rubric=tuple(body.question.rubric))
        with _Slot():
            result = scorer.score(q, body.answer)
        return {"rating": result.rating, "rationale": result.rationale, "evidence": list(result.evidence),
                "needs_review": result.needs_review, "scorer": scorer_meta}

    def _writer():
        if writer is None:
            raise HTTPException(503, {"reason": "not_configured", "detail": "The question writer needs Amazon Bedrock (BEDROCK_MODEL_ID)."})
        return writer

    @app.post("/v1/questions/knowledge", dependencies=[Depends(caller)])
    def knowledge(body: KnowledgeIn) -> Dict[str, Any]:
        w = _writer()
        try:
            with _Slot():
                qs = w.knowledge_round(body.brief.brief(), body.mcq_count, body.theory_count)
        except AdaptiveError:
            raise HTTPException(503, {"reason": "questions_unavailable"})
        return {"questions": [_written(q) for q in qs], "writer": w.name}

    @app.post("/v1/questions/first", dependencies=[Depends(caller)])
    def first(body: FirstIn) -> Dict[str, Any]:
        w = _writer()
        try:
            with _Slot():
                q, decision = w.first_scenario(body.brief.brief())
        except AdaptiveError:
            raise HTTPException(503, {"reason": "questions_unavailable"})
        return {"question": _written(q), "decision": decision, "writer": w.name}

    @app.post("/v1/questions/next", dependencies=[Depends(caller)])
    def next_question(body: NextIn) -> Dict[str, Any]:
        w = _writer()
        try:
            with _Slot():
                q, decision = w.next_scenario(body.brief.brief(), [_exchange(e) for e in body.history])
        except AdaptiveError:
            raise HTTPException(503, {"reason": "questions_unavailable"})
        return {"question": _written(q), "decision": decision, "writer": w.name}

    @app.post("/v1/voice", dependencies=[Depends(caller)])
    def speak(body: VoiceIn) -> Response:
        if voice is None:
            raise HTTPException(404, {"reason": "not_configured"})
        try:
            with _Slot():
                audio = voice.audio(body.text, voice=body.voice)
        except ValueError as exc:
            raise HTTPException(422, {"reason": "invalid", "detail": str(exc)[:200]})
        except HTTPException:
            raise
        except Exception as exc:  # Polly down or not allowed
            log.warning("ai voice failed (%s)", type(exc).__name__)
            raise HTTPException(502, {"reason": "voice_failed"})
        return Response(audio, media_type="audio/mpeg")

    def _transcriber():
        if transcriber is None:
            raise HTTPException(404, {"reason": "not_configured"})
        return transcriber

    @app.post("/v1/transcribe/start", dependencies=[Depends(caller)])
    def transcribe_start(body: TranscribeIn) -> Dict[str, Any]:
        t = _transcriber()
        try:
            return {"job": t.start(body.session_id, body.turn_index)}
        except Exception as exc:
            log.warning("ai transcribe start failed (%s)", type(exc).__name__)
            raise HTTPException(502, {"reason": "transcribe_failed"})

    @app.get("/v1/transcribe/{session_id}/{turn_index}", dependencies=[Depends(caller)])
    def transcribe_result(session_id: str, turn_index: int) -> Dict[str, Any]:
        try:
            TranscribeIn(session_id=session_id, turn_index=turn_index)  # same checks as the start call
        except ValidationError:
            raise HTTPException(422, {"reason": "invalid"})
        t = _transcriber()
        try:
            text = t.fetch(session_id, turn_index)
        except Exception as exc:
            log.warning("ai transcribe fetch failed (%s)", type(exc).__name__)
            return {"status": "failed", "text": None}
        return {"status": "running", "text": None} if text is None else {"status": "done", "text": text}

    # ---------------------------------------------------------------- open-source voice pipeline
    def _tts():
        if tts is None:
            raise HTTPException(404, {"reason": "not_configured", "detail": "Kokoro is not installed here (pip install ai[voice])."})
        return tts

    @app.post("/v1/speech/plan", dependencies=[Depends(caller)])
    def speech_plan(body: SpeechPlanIn) -> Dict[str, Any]:
        try:
            sentences = _tts().plan(body.text)
        except ValueError as exc:
            raise HTTPException(422, {"reason": "invalid", "detail": str(exc)[:200]})
        return {"sentences": [{"text": x.text, "pause_after_s": x.pause_after_s, "speed": x.speed} for x in sentences]}

    @app.post("/v1/speech", dependencies=[Depends(caller)])
    def speech(body: SpeechIn) -> Response:
        voice_ = _tts()
        try:
            with _Slot():
                audio = voice_.sentence_audio(body.text, body.index)
        except IndexError:
            raise HTTPException(404, {"reason": "no_such_sentence"})
        except ValueError as exc:
            raise HTTPException(422, {"reason": "invalid", "detail": str(exc)[:200]})
        return Response(audio, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/v1/speech/clip/{name}", dependencies=[Depends(caller)])
    def speech_clip(name: str) -> Response:
        try:
            audio = _tts().clip(name)
        except KeyError:
            raise HTTPException(404, {"reason": "no_such_clip"})
        return Response(audio, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})

    @app.websocket("/v1/listen")
    async def listen(ws: WebSocket) -> None:
        """Live listening: 16 kHz mono PCM16 frames in (binary), JSON events out, then the socket closes.
        Send {"type": "finish"} to end now (Finish early, or the answer window closed)."""
        if token:
            sent = ws.headers.get("authorization", "")
            given = sent[7:].encode() if sent.lower().startswith("bearer ") else b""
            if not hmac.compare_digest(given, token):
                await ws.close(code=4401)
                return
        if listener_factory is None:
            await ws.close(code=4404)
            return
        # No per-minute limiter here: every request comes from the backend's one address. Open sockets are capped by `listens` below.
        try:
            max_seconds = min(3600.0, max(5.0, float(ws.query_params.get("max_seconds", "300"))))
        except ValueError:
            max_seconds = 300.0
        if not listens.acquire(blocking=False):  # never queue: a busy service says so at once
            await ws.close(code=4503)
            return
        try:
            await ws.accept()
            started = time.monotonic()
            live = await run_in_threadpool(listener_factory, max_seconds)  # loads Silero: not on the event loop
            reason = "closed"
            deadline = started + max_seconds + 10  # the answer window plus a little, whatever the client does
            audio_budget = int(max_seconds * 32000 * 1.5) + 64000  # 16 kHz PCM16 is 32000 bytes a second; 50% slack
            received = 0
            try:
                while True:
                    left = deadline - time.monotonic()
                    timed_out = left <= 0
                    message = None
                    if not timed_out:
                        try:  # no frame for 30 s (or the deadline) ends the answer
                            message = await asyncio.wait_for(ws.receive(), timeout=min(30.0, left))
                        except asyncio.TimeoutError:
                            timed_out = True
                    if timed_out:
                        transcript = await run_in_threadpool(live.finish)
                        reason = "timeout"
                        await ws.send_json({"type": "ended", "reason": "timeout", "transcript": transcript})
                        await ws.close()
                        return
                    if message.get("type") == "websocket.disconnect":
                        break
                    if message.get("bytes") is not None:
                        received += len(message["bytes"])
                        if len(message["bytes"]) > 64000 or received > audio_budget:  # 2 s per message; no more audio than the window holds
                            reason = "too_large"
                            await ws.close(code=4413)
                            return
                        for event in await run_in_threadpool(live.feed, message["bytes"]):
                            await ws.send_json(event)
                            if event["type"] == "ended":
                                reason = event["reason"]
                                await ws.close()
                                return
                    elif message.get("text") and '"finish"' in message["text"][:200]:
                        transcript = await run_in_threadpool(live.finish)
                        reason = "finished"
                        await ws.send_json({"type": "ended", "reason": "finished", "transcript": transcript})
                        await ws.close()
                        return
            except WebSocketDisconnect:
                pass
            finally:  # metadata only, never the words
                log.info("ai WS /v1/listen -> %s after %.1f s", reason, time.monotonic() - started)
        finally:
            listens.release()

    @app.post("/v1/face/match", dependencies=[Depends(caller)])
    def face_match(body: FaceMatchIn) -> Dict[str, Any]:
        """Same person or not, for a camera frame and a reference photo. Neither picture is stored or logged."""
        if face_matcher is None:
            raise HTTPException(404, {"reason": "not_configured"})
        import base64
        import binascii
        from ..face_match import match_bytes
        try:
            image, reference = base64.b64decode(body.image_b64, validate=True), base64.b64decode(body.reference_b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(422, {"reason": "invalid_image"})
        try:
            with _Slot():
                result = match_bytes(face_matcher, image, reference)
        except HTTPException:
            raise
        except Exception as exc:
            log.warning("ai face match failed (%s)", type(exc).__name__)
            raise HTTPException(502, {"reason": "face_match_failed"})
        return {"same_person": result.same_person, "score": result.score, "reason": result.reason, "model": face_matcher.name}

    @app.post("/v1/speakers", dependencies=[Depends(caller)])
    async def count_speakers(request: Request) -> Dict[str, Any]:
        if speakers is None:
            raise HTTPException(404, {"reason": "not_configured"})
        data = await request.body()
        if not data or len(data) > 25 * 1024 * 1024:
            raise HTTPException(413, {"reason": "too_large"})
        def count() -> Dict[str, Any]:  # runs in a worker thread: waiting for a free slot must not block the event loop
            with _Slot():
                if hasattr(speakers, "talk_seconds"):
                    from ..speakers.second_speaker import MIN_SECONDS_PER_SPEAKER
                    seconds = speakers.talk_seconds(data)
                    return {"speakers": sum(1 for t in seconds if t >= MIN_SECONDS_PER_SPEAKER),
                            "talk_seconds": [round(t, 1) for t in seconds], "min_seconds": MIN_SECONDS_PER_SPEAKER}
                return {"speakers": speakers.count_speakers(data)}

        try:
            out = await run_in_threadpool(count)
        except HTTPException:
            raise  # busy (503) stays a 503
        except Exception as exc:
            log.warning("ai speakers failed (%s)", type(exc).__name__)
            raise HTTPException(502, {"reason": "speakers_failed"})
        return out

    return app
