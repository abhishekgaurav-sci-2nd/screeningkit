"""The open-source voice pipeline through the backend: Kokoro sentences and clips, and live listening over the backend's
WebSocket, with a fake voice and a fake listener (no models). Also: the browser fallback when the pipeline is off."""
import json
import unittest
from types import SimpleNamespace

from helpers import HAVE_API, cleanup, make_client
from test_api import NO_KNOWLEDGE_ROUND, new_session


class FakeSpeech:
    def plan(self, text):
        parts = [p for p in text.replace("?", "?|").replace(". ", ".|").split("|") if p.strip()]
        return [SimpleNamespace(text=p.strip(), pause_after_s=0.4, speed=0.95) for p in parts]  # like KokoroVoice.plan

    def sentence_audio(self, text, index):
        plan = self.plan(text)
        if index >= len(plan):
            raise IndexError(index)
        return b"RIFF" + plan[index].text.encode()

    def clip(self, name):
        if name not in ("okay", "got_it", "still_listening"):
            raise KeyError(name)
        return b"RIFF" + name.encode()


class FakeLive:
    """Ends the answer after 3 audio messages with fixed words, like the real listener's 'silence' end."""
    def __init__(self, max_seconds):
        self.max_seconds, self.n = max_seconds, 0

    def feed(self, data):
        self.n += 1
        if self.n == 1:
            return [{"type": "partial", "text": "I would profile"}]
        if self.n == 3:
            return [{"type": "ended", "reason": "silence", "transcript": "I would profile the job first."}]
        return []

    def finish(self):
        return "I would profile"


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class OpenVoicePipelineTests(unittest.TestCase):
    def setUp(self):
        from app.voice_pipeline import LocalListen, LocalSpeech
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.made = []
        def factory(max_seconds):
            live = FakeLive(max_seconds)
            self.made.append(live)
            return live
        self.ctx.speech, self.ctx.listen = LocalSpeech(FakeSpeech()), LocalListen(factory)
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        self.sid = session["session_id"]
        self.base = "/sessions/%s/interview" % self.sid

    def test_state_says_open_and_speech_is_served_sentence_by_sentence(self):
        st = self.c.post(self.base + "/start").json()
        self.assertEqual(st["voice_pipeline"], "open")
        plan = self.c.get(self.base + "/speech/0").json()["sentences"]
        self.assertGreaterEqual(len(plan), 1)
        r = self.c.get(self.base + "/speech/0/0")
        self.assertEqual((r.status_code, r.headers["content-type"], r.content[:4]), (200, "audio/wav", b"RIFF"))
        self.assertEqual(self.c.get(self.base + "/speech/0/99").status_code, 404)
        self.assertEqual(self.c.get(self.base + "/speech/5").status_code, 404)        # not asked yet
        self.assertEqual(self.c.get(self.base + "/clip/okay").status_code, 200)
        self.assertEqual(self.c.get(self.base + "/clip/nope").status_code, 404)
        self.assertEqual(self.c.get("/sessions/%s/interview/clip/okay" % ("0" * 32)).status_code, 404)  # no such session

    def test_live_answer_over_the_websocket_is_saved_as_the_whisper_transcript(self):
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")
        events = []
        with self.c.websocket_connect(self.base + "/listen/0") as ws:
            for _ in range(3):
                ws.send_bytes(b"\x00" * 3200)
            while True:
                e = ws.receive_json()
                events.append(e)
                if e["type"] == "ended":
                    break
        self.assertEqual([e["type"] for e in events], ["partial", "ended"])
        self.assertTrue(1 <= self.made[0].max_seconds <= 300)  # the time left in the answer window
        # the browser sends what it has; the server's Whisper words win
        st = self.c.post(self.base + "/answer", json={"transcript": "browser words", "source": "speech"}).json()
        self.assertEqual(st["question_number"], 2)
        turn0 = self.c.get("/sessions/%s/interview/transcript" % self.sid).json()[0]
        self.assertEqual((turn0["transcript"], turn0["source"]), ("I would profile the job first.", "whisper"))

    def test_finish_early_over_the_websocket(self):
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")
        with self.c.websocket_connect(self.base + "/listen/0") as ws:
            ws.send_bytes(b"\x00" * 3200)
            self.assertEqual(ws.receive_json()["type"], "partial")
            ws.send_text(json.dumps({"type": "finish"}))
            self.assertEqual(ws.receive_json(), {"type": "ended", "reason": "finished", "transcript": "I would profile"})

    def test_listening_only_for_the_current_open_answer(self):
        from starlette.websockets import WebSocketDisconnect
        self.c.post(self.base + "/start")
        for path, code in [(self.base + "/listen/0", 4409),                       # window not open yet
                           ("/sessions/%s/interview/listen/0" % ("0" * 32), 4409)]:  # no such session
            with self.assertRaises(WebSocketDisconnect) as closed:
                with self.c.websocket_connect(path) as ws:
                    ws.receive_json()
            self.assertEqual(closed.exception.code, code)
        self.c.post(self.base + "/window")
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.c.websocket_connect(self.base + "/listen/1") as ws:          # not the current question
                ws.receive_json()
        self.assertEqual(closed.exception.code, 4409)


    def test_when_listening_cannot_start_the_handshake_is_refused_so_the_browser_falls_back(self):
        from starlette.websockets import WebSocketDisconnect

        class Down:
            async def start(self, max_seconds):
                raise ConnectionRefusedError("the AI service is busy")

            async def relay(self, *a, **k):
                raise AssertionError("must not be reached")
        self.ctx.listen = Down()
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.c.websocket_connect(self.base + "/listen/0") as ws:  # refused BEFORE accept: never opens
                ws.receive_json()
        self.assertEqual(closed.exception.code, 4503)
        self.assertEqual(self.ctx.listening, set())

    def test_remote_listen_start_fails_cleanly_when_the_service_is_down(self):
        import asyncio
        from app.voice_pipeline import RemoteListen
        with self.assertRaises(OSError):
            asyncio.run(RemoteListen("http://127.0.0.1:1", "t").start(5))

    def test_a_second_socket_for_the_same_answer_is_refused(self):
        from starlette.websockets import WebSocketDisconnect
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")
        with self.c.websocket_connect(self.base + "/listen/0") as first:
            first.send_bytes(b"\x00" * 3200)
            self.assertEqual(first.receive_json()["type"], "partial")
            with self.assertRaises(WebSocketDisconnect) as closed:
                with self.c.websocket_connect(self.base + "/listen/0") as second:
                    second.receive_json()
            self.assertEqual(closed.exception.code, 4429)
        self.assertEqual(self.ctx.listening, set())  # released when the first one closed

    def test_an_oversized_frame_closes_the_socket(self):
        from starlette.websockets import WebSocketDisconnect
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.c.websocket_connect(self.base + "/listen/0") as ws:
                ws.send_bytes(b"\x00" * 70000)  # more than 2 s of audio in one message
                ws.receive_json()
        self.assertEqual(closed.exception.code, 4413)

    def test_a_silent_socket_is_ended_not_held_open(self):
        from unittest import mock
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")
        with mock.patch("app.voice_pipeline.IDLE_SECONDS", 0.2):
            with self.c.websocket_connect(self.base + "/listen/0") as ws:
                event = ws.receive_json()
        self.assertEqual((event["type"], event["reason"]), ("ended", "timeout"))

    def test_audio_budget(self):
        from app.voice_pipeline import AudioBudget, MAX_FRAME_BYTES
        b = AudioBudget(1)  # one second of answer window: 48000 bytes plus one frame
        self.assertTrue(b.take(MAX_FRAME_BYTES))
        self.assertFalse(b.take(MAX_FRAME_BYTES + 1))  # one frame is never bigger than the limit
        small = AudioBudget(1)
        taken = 0
        while small.take(16000):
            taken += 16000
            self.assertLess(taken, 400000)
        self.assertGreater(taken, 0)

    def test_typed_answers_are_kept_as_typed(self):
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")
        self.ctx.live_transcripts[(self.sid, 0)] = "whisper words"
        self.c.post(self.base + "/answer", json={"transcript": "typed words", "source": "typed"})
        turn0 = self.c.get("/sessions/%s/interview/transcript" % self.sid).json()[0]
        self.assertEqual((turn0["transcript"], turn0["source"]), ("typed words", "typed"))


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class BrowserFallbackTests(unittest.TestCase):
    def test_pipeline_off_means_browser_voice_and_no_listening(self):
        from starlette.websockets import WebSocketDisconnect
        c = make_client()
        self.addCleanup(cleanup, c)
        _, _, _, session = new_session(c, NO_KNOWLEDGE_ROUND)
        base = "/sessions/%s/interview" % session["session_id"]
        self.assertEqual(c.post(base + "/start").json()["voice_pipeline"], "browser")
        self.assertEqual(c.get(base + "/speech/0").status_code, 404)
        self.assertEqual(c.get(base + "/clip/okay").status_code, 404)
        c.post(base + "/window")
        with self.assertRaises(WebSocketDisconnect) as closed:
            with c.websocket_connect(base + "/listen/0") as ws:
                ws.receive_json()
        self.assertEqual(closed.exception.code, 4404)


if __name__ == "__main__":
    unittest.main()


class FakeAIService:
    """A real WebSocket server standing in for the AI service's /v1/listen, so RemoteListen (the production path) is tested end to end."""

    def __init__(self, script):
        import asyncio
        import threading
        self.script, self.seen = script, {"auth": None, "frames": 0, "text": []}
        self.loop = asyncio.new_event_loop()
        started = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)
            from websockets.asyncio.server import serve

            async def handler(ws):
                self.seen["auth"] = ws.request.headers.get("Authorization")
                await self.script(ws, self.seen)

            async def main():
                self.server = await serve(handler, "127.0.0.1", 0)
                self.port = self.server.sockets[0].getsockname()[1]
                started.set()
                await self.server.wait_closed()
            self.loop.run_until_complete(main())
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        started.wait(5)

    def close(self):
        self.loop.call_soon_threadsafe(self.server.close)
        self.thread.join(5)


async def ends_after_three_frames(ws, seen):
    import json
    async for message in ws:
        if isinstance(message, bytes):
            seen["frames"] += 1
            if seen["frames"] == 1:
                await ws.send(json.dumps({"type": "partial", "text": "I would profile"}))
            if seen["frames"] == 3:
                await ws.send(json.dumps({"type": "ended", "reason": "silence", "transcript": "I would profile the job first."}))
                return
        else:
            seen["text"].append(message)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class RemoteListenTests(unittest.TestCase):
    def setUp(self):
        from app.voice_pipeline import RemoteListen
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        self.base = "/sessions/%s/interview" % session["session_id"]
        self.c.post(self.base + "/start")
        self.c.post(self.base + "/window")

    def service(self, script):
        from app.voice_pipeline import RemoteListen
        fake = FakeAIService(script)
        self.addCleanup(fake.close)
        self.ctx.listen = RemoteListen("http://127.0.0.1:%d" % fake.port, "t0ken")
        return fake

    def test_audio_goes_through_with_the_token_and_the_service_answer_comes_back(self):
        fake = self.service(ends_after_three_frames)
        events = []
        with self.c.websocket_connect(self.base + "/listen/0") as ws:
            for _ in range(3):
                ws.send_bytes(b"\x00" * 3200)
            while True:
                e = ws.receive_json()
                events.append(e)
                if e["type"] == "ended":
                    break
            for _ in range(50):  # stay connected until the backend has stored the words (the test client cancels a handler that is still closing)
                if self.ctx.live_transcripts:
                    break
                __import__("time").sleep(0.1)
        self.assertEqual([e["type"] for e in events], ["partial", "ended"])
        self.assertEqual(fake.seen["auth"], "Bearer t0ken")
        self.assertEqual(fake.seen["frames"], 3)
        st = self.c.post(self.base + "/answer", json={"transcript": "browser words", "source": "speech"}).json()
        turn0 = self.c.get(self.base + "/transcript").json()[0]
        self.assertEqual((turn0["transcript"], turn0["source"]), ("I would profile the job first.", "whisper"))

    def test_the_browser_leaving_tells_the_service_to_finish(self):
        import json
        fake = self.service(ends_after_three_frames)
        with self.c.websocket_connect(self.base + "/listen/0") as ws:
            ws.send_bytes(b"\x00" * 3200)
            self.assertEqual(ws.receive_json()["type"], "partial")
        for _ in range(50):
            if fake.seen["text"]:
                break
            __import__("time").sleep(0.1)
        self.assertEqual([json.loads(x)["type"] for x in fake.seen["text"]], ["finish"])

    def test_a_service_that_refuses_the_connection_means_the_browser_falls_back(self):
        from starlette.websockets import WebSocketDisconnect

        async def refuses(ws, seen):
            await ws.close(code=1013)
        self.service(refuses)  # accepts the TCP connection but closes at once
        with self.assertRaises(WebSocketDisconnect):
            with self.c.websocket_connect(self.base + "/listen/0") as ws:
                ws.send_bytes(b"\x00" * 3200)
                ws.receive_json()


class RemoteSpeechTests(unittest.TestCase):
    def test_the_plan_sentence_and_clip_calls(self):
        from app.voice_pipeline import RemoteSpeech
        calls = []

        class Client:
            def request(self, method, path, json=None, timeout=0):
                calls.append((method, path, json))
                return SimpleNamespace(json=lambda: {"sentences": [{"text": "Hi.", "pause_after_s": 0.4, "speed": 0.95}]}, content=b"RIFFdata")
        s = RemoteSpeech(Client())
        self.assertEqual(s.plan("Hi.")[0]["text"], "Hi.")
        self.assertEqual(s.sentence_audio("Hi.", 0), b"RIFFdata")
        self.assertEqual(s.clip("got_it"), b"RIFFdata")
        self.assertEqual([c[:2] for c in calls], [("POST", "/v1/speech/plan"), ("POST", "/v1/speech"), ("GET", "/v1/speech/clip/got_it")])
        self.assertEqual(calls[1][2], {"text": "Hi.", "index": 0})
