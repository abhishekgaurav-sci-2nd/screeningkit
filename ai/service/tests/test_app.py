"""Tests for the AI service with fake models: no network, no AWS. Skipped when fastapi is not installed."""
import importlib.util
import json
import shutil
import tempfile
import unittest

HAS_FASTAPI = all(importlib.util.find_spec(m) for m in ("fastapi", "httpx"))

RUBRIC = ["Names no concrete step", "Names a step but no reason", "Clear steps with reasons", "Clear steps, trade-offs and metrics"]
BRIEF = {"title": "Backend engineer", "level": 2, "skills": ["python", "sql"], "job_description": "Build REST services.", "notes": ""}
SECRET_ANSWER = "I would profile the nightly import first because guessing wastes time. TOP-SECRET-CANDIDATE-WORDS."


def fake_model(prompt, max_tokens=None, temperature=None):
    if "You are scoring one answer" in prompt:
        return json.dumps({"rating": 7, "rationale": "Clear method.", "evidence": ["I would profile the nightly import first"]})
    if "written knowledge round" in prompt:
        return json.dumps({"mcq": [{"question": "Which index type is the PostgreSQL default?", "skill": "sql",
                                    "options": ["Hash", "B-tree", "GIN", "BRIN"], "correct_index": 1}],
                           "theory": [{"question": "Explain how you would find a slow API endpoint.", "skill": "python", "rubric": RUBRIC}]})
    first = "first scenario question" in prompt
    return json.dumps({"question": "A nightly load got twice as slow. How would you find out why?", "skill": "sql", "rubric": RUBRIC,
                       "difficulty": 3 if first else 4, "assessment": "none" if first else "strong",
                       "move": "start" if first else "harder", "reason": "fake"})


@unittest.skipUnless(HAS_FASTAPI, "fastapi is not installed")
class AIServiceTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from ai.answer_scoring.scorer import LLMScorer
        from ai.question_writer.writer import LLMQuestionWriter
        from ai.service.app import create_app
        from ai.shared.config import AISettings
        from ai.speech_to_text.transcribe import Transcriber
        from ai.testing import FakeBucket, FakePolly, FakeTranscribeClient
        from ai.voice.polly import PollyVoice

        self.tmp = tempfile.mkdtemp(prefix="ai-svc-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.settings = AISettings(service_token="t0ken", service_rate_per_minute=1000)
        self.make = lambda **kw: TestClient(create_app(
            scorer=kw.get("scorer", LLMScorer(fake_model, "fake-model")),
            writer=kw.get("writer", LLMQuestionWriter(fake_model, "fake-writer")),
            voice=kw.get("voice", PollyVoice("Kajal", "neural", "ap-south-1", self.tmp, client=FakePolly())),
            transcriber=kw.get("transcriber", Transcriber("bkt", "media/", "en-IN", "r", client=FakeTranscribeClient(), s3=FakeBucket())),
            settings=kw.get("settings", self.settings), tts=kw.get("tts"), listener_factory=kw.get("listener_factory"), warm_up=False, face_matcher=kw.get("face_matcher")))
        self.c = self.make()
        self.auth = {"Authorization": "Bearer t0ken"}

    def post(self, path, body, client=None):
        return (client or self.c).post(path, json=body, headers=self.auth)

    # --- access
    def test_health_needs_no_token_everything_else_does(self):
        self.assertEqual(self.c.get("/health").json(), {"status": "ok"})
        self.assertEqual(self.c.get("/ready").status_code, 401)
        self.assertEqual(self.c.get("/ready", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        self.assertEqual(self.c.post("/v1/score", json={"question": {"text": "Q?"}, "answer": "a"}).status_code, 401)
        ready = self.c.get("/ready", headers=self.auth).json()
        self.assertEqual((ready["question_writer"], ready["voice"], ready["transcribe"], ready["auth"]), (True, True, True, True))
        self.assertEqual(ready["scorer"]["name"], "fake-model")

    def test_no_api_docs_are_exposed(self):
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(self.c.get(path).status_code, 404)

    def test_docs_only_when_switched_on(self):
        from ai.shared.config import AISettings
        c = self.make(settings=AISettings(service_token="t0ken", service_docs=True))
        self.assertEqual(c.get("/docs").status_code, 200)
        self.assertIn("HTTPBearer", c.get("/openapi.json").text)  # the Authorize button for the token
        self.assertEqual(c.get("/ready").status_code, 401)  # docs on does not switch the token off


    def test_unauthenticated_requests_are_refused_before_the_body_is_read(self):
        def chunks():  # no Content-Length: sent in pieces
            for _ in range(200):
                yield b"x" * 4096
        r = self.c.post("/v1/score", content=chunks(), headers={"content-type": "application/json"})
        self.assertEqual(r.status_code, 401)

    def test_a_body_without_content_length_is_still_capped(self):
        def chunks():
            for _ in range(80):
                yield b"x" * 8192  # 640 KB, over the 256 KB limit
        r = self.c.post("/v1/score", content=chunks(), headers={**self.auth, "content-type": "application/json"})
        self.assertEqual(r.status_code, 413)
        small = self.c.post("/v1/score", json={"question": {"text": "Q?"}, "answer": "a"}, headers=self.auth)
        self.assertEqual(small.status_code, 200)  # the replayed body still reaches the handler

    # --- scoring
    def test_score_round_trip(self):
        r = self.post("/v1/score", {"question": {"id": "py-1", "text": "How would you fix a slow job?", "rubric": RUBRIC}, "answer": SECRET_ANSWER})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["rating"], body["needs_review"], body["scorer"]["is_placeholder"]), (7, False, False))
        self.assertEqual(body["evidence"], ["I would profile the nightly import first"])

    def test_limits_on_size_and_fields(self):
        self.assertEqual(self.post("/v1/score", {"question": {"text": "Q?", "rubric": RUBRIC + ["fifth"]}, "answer": "a"}).status_code, 422)
        self.assertEqual(self.post("/v1/score", {"question": {"text": "x" * 4001}, "answer": "a"}).status_code, 422)
        big = self.c.post("/v1/score", content=b"{" + b" " * (300 * 1024) + b"}", headers={**self.auth, "Content-Type": "application/json"})
        self.assertEqual(big.status_code, 413)

    def test_rate_limit_per_caller(self):
        from ai.shared.config import AISettings
        c = self.make(settings=AISettings(service_token="t0ken", service_rate_per_minute=3))
        codes = [c.get("/ready", headers=self.auth).status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])

    def test_logs_never_contain_candidate_text(self):
        with self.assertLogs("screenkit.ai", level="INFO") as logs:
            self.post("/v1/score", {"question": {"text": "Q?", "rubric": RUBRIC}, "answer": SECRET_ANSWER})
        self.assertTrue(any("/v1/score -> 200" in line for line in logs.output))
        self.assertFalse(any("TOP-SECRET" in line for line in logs.output))

    # --- question writer
    def test_question_writer_endpoints(self):
        k = self.post("/v1/questions/knowledge", {"brief": BRIEF, "mcq_count": 1, "theory_count": 1}).json()
        self.assertEqual([q["type"] for q in k["questions"]], ["mcq", "theory"])
        self.assertEqual(k["questions"][0]["answer"], [1])
        f = self.post("/v1/questions/first", {"brief": BRIEF}).json()
        self.assertEqual(f["decision"]["move"], "start")
        n = self.post("/v1/questions/next", {"brief": BRIEF, "history": [{"question": {"text": f["question"]["text"]}, "answer": SECRET_ANSWER, "difficulty": 3}]}).json()
        self.assertEqual((n["decision"]["assessment"], n["decision"]["move"]), ("strong", "harder"))

    def test_question_writer_errors(self):
        from ai.question_writer.writer import LLMQuestionWriter
        none = self.make(writer=None)
        r = self.post("/v1/questions/first", {"brief": BRIEF}, client=none)
        self.assertEqual((r.status_code, r.json()["detail"]["reason"]), (503, "not_configured"))
        broken = self.make(writer=LLMQuestionWriter(lambda p, **kw: "not json", "broken"))
        r = self.post("/v1/questions/first", {"brief": BRIEF}, client=broken)
        self.assertEqual((r.status_code, r.json()["detail"]["reason"]), (503, "questions_unavailable"))
        self.assertEqual(self.post("/v1/questions/next", {"brief": BRIEF, "history": []}).status_code, 422)

    # --- voice and transcribe
    def test_voice(self):
        r = self.post("/v1/voice", {"text": "Hello there"})
        self.assertEqual((r.status_code, r.headers["content-type"], r.content), (200, "audio/mpeg", b"MP3:Hello there"))
        self.assertEqual(self.post("/v1/voice", {"text": "Hi", "voice": "../etc"}).status_code, 422)
        self.assertEqual(self.post("/v1/voice", {"text": "Hi"}, client=self.make(voice=None)).status_code, 404)

    def test_bad_transcribe_paths_are_refused_not_500(self):
        for path in ("/v1/transcribe/zzz/1", "/v1/transcribe/%s/99999999999" % ("0" * 32), "/v1/transcribe/%00/1"):
            self.assertEqual(self.c.get(path, headers=self.auth).status_code, 422, path)

    def test_transcribe(self):
        sid = "a" * 32
        self.assertEqual(self.post("/v1/transcribe/start", {"session_id": sid, "turn_index": 0}).status_code, 200)
        done = self.c.get("/v1/transcribe/%s/0" % sid, headers=self.auth).json()
        self.assertEqual(done["status"], "done")
        self.assertEqual(self.post("/v1/transcribe/start", {"session_id": "../../x", "turn_index": 0}).status_code, 422)
        self.assertEqual(self.post("/v1/transcribe/start", {"session_id": sid, "turn_index": 0}, client=self.make(transcriber=None)).status_code, 404)


# These endpoint tests need the feature folders that arrive in later pull requests; they switch on by themselves once a folder exists.
@unittest.skipUnless(HAS_FASTAPI and importlib.util.find_spec("numpy") and importlib.util.find_spec("ai.tts") and importlib.util.find_spec("ai.listen"),
                     "fastapi, numpy or the voice and listening folders are not available")
class VoicePipelineEndpointTests(unittest.TestCase):
    """Kokoro speech, ready-made clips and the live-listening WebSocket, with a fake voice and a fake listener."""

    def setUp(self):
        from fastapi.testclient import TestClient
        from ai.listen.endpointing import ListenSettings
        from ai.listen.session import LiveListening
        from ai.listen.tests.test_session import CannedWhisper, LoudIsSpeech
        from ai.service.app import create_app
        from ai.shared.config import AISettings
        from ai.tts.kokoro_voice import KokoroVoice
        from ai.tts.tests.test_kokoro_voice import FakePipeline
        self.tmp = tempfile.mkdtemp(prefix="ai-voice-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.settings = AISettings(service_token="t0ken", service_rate_per_minute=1000, data_dir=self.tmp)
        tts = KokoroVoice(self.settings, pipeline=FakePipeline())
        factory = lambda max_seconds: LiveListening(LoudIsSpeech(), CannedWhisper("I would check the logs"), ListenSettings(max_seconds=max_seconds))
        self.c = TestClient(create_app(scorer=None, writer=None, voice=None, transcriber=None, settings=self.settings,
                                       tts=tts, listener_factory=factory, speakers=None, warm_up=False))
        self.auth = {"Authorization": "Bearer t0ken"}

    def test_speech_plan_sentence_and_clip(self):
        plan = self.c.post("/v1/speech/plan", json={"text": "Thanks. How would you start?"}, headers=self.auth).json()
        self.assertEqual([x["text"] for x in plan["sentences"]], ["Thanks.", "How would you start?"])
        r = self.c.post("/v1/speech", json={"text": "Thanks. How would you start?", "index": 1}, headers=self.auth)
        self.assertEqual((r.status_code, r.headers["content-type"], r.content[:4]), (200, "audio/wav", b"RIFF"))
        self.assertEqual(self.c.post("/v1/speech", json={"text": "Thanks.", "index": 3}, headers=self.auth).status_code, 404)
        self.assertEqual(self.c.get("/v1/speech/clip/got_it", headers=self.auth).status_code, 200)
        self.assertEqual(self.c.get("/v1/speech/clip/nope", headers=self.auth).status_code, 404)
        self.assertEqual(self.c.post("/v1/speech/plan", json={"text": "Hi."}).status_code, 401)
        ready = self.c.get("/ready", headers=self.auth).json()
        self.assertEqual((ready["tts"], ready["listen"], ready["speakers"]), (True, True, False))

    def test_live_listening_websocket(self):
        import numpy as np
        loud = (np.full(16000 * 2, 0.3, np.float32) * 32767).astype("<i2").tobytes()
        quiet = bytes(16000 * 2 * 3)
        events = []
        with self.c.websocket_connect("/v1/listen?max_seconds=60", headers=self.auth) as ws:
            for chunk in [loud[i:i + 6400] for i in range(0, len(loud), 6400)] + [quiet[i:i + 6400] for i in range(0, len(quiet), 6400)]:
                ws.send_bytes(chunk)
            while True:
                e = ws.receive_json()
                events.append(e)
                if e["type"] == "ended":
                    break
        self.assertEqual([e["type"] for e in events], ["partial", "ended"])
        self.assertEqual((events[-1]["reason"], events[-1]["transcript"]), ("silence", "I would check the logs"))

    def test_websocket_finish_and_token(self):
        import numpy as np
        loud = (np.full(16000, 0.3, np.float32) * 32767).astype("<i2").tobytes()
        with self.c.websocket_connect("/v1/listen", headers=self.auth) as ws:
            ws.send_bytes(loud)
            ws.send_text('{"type": "finish"}')
            self.assertEqual(ws.receive_json(), {"type": "ended", "reason": "finished", "transcript": "I would check the logs"})
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect) as refused:
            with self.c.websocket_connect("/v1/listen", headers={"Authorization": "Bearer wrong"}) as ws:
                ws.receive_json()
        self.assertEqual(refused.exception.code, 4401)


if __name__ == "__main__":
    unittest.main()


class FakeFaceMatcher:
    """Same person when the two pictures have the same average colour (enough to test the plumbing)."""
    name = "fake-face"

    def match(self, a, b):
        from ai.face_match.matcher import MatchResult
        same = abs(float(a.mean()) - float(b.mean())) < 5
        return MatchResult(same, 0.9 if same else 0.1, "compared")


@unittest.skipUnless(HAS_FASTAPI and importlib.util.find_spec("cv2") and importlib.util.find_spec("ai.face_match"), "fastapi, opencv or the face match folder is not available")
class FaceMatchEndpointTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from ai.service.app import create_app
        from ai.shared.config import AISettings
        settings = AISettings(service_token="t0ken", service_rate_per_minute=1000)
        self.make = lambda fm: TestClient(create_app(scorer=None, writer=None, voice=None, transcriber=None, settings=settings,
                                                     tts=None, listener_factory=None, warm_up=False, face_matcher=fm))
        self.auth = {"Authorization": "Bearer t0ken"}

    @staticmethod
    def jpeg_b64(value):
        import base64
        import cv2
        import numpy as np
        ok, buf = cv2.imencode(".jpg", np.full((60, 80, 3), value, np.uint8))
        return base64.b64encode(buf.tobytes()).decode()

    def test_off_unless_a_matcher_is_configured(self):
        c = self.make(None)
        body = {"image_b64": self.jpeg_b64(100), "reference_b64": self.jpeg_b64(100)}
        self.assertEqual(c.post("/v1/face/match", json=body, headers=self.auth).status_code, 404)
        self.assertIsNone(c.get("/ready", headers=self.auth).json()["face_match"])

    def test_compares_two_pictures(self):
        c = self.make(FakeFaceMatcher())
        self.assertEqual(c.post("/v1/face/match", json={"image_b64": "x", "reference_b64": "y"}).status_code, 401)
        same = c.post("/v1/face/match", json={"image_b64": self.jpeg_b64(100), "reference_b64": self.jpeg_b64(100)}, headers=self.auth).json()
        other = c.post("/v1/face/match", json={"image_b64": self.jpeg_b64(100), "reference_b64": self.jpeg_b64(200)}, headers=self.auth).json()
        self.assertEqual((same["same_person"], same["model"]), (True, "fake-face"))
        self.assertFalse(other["same_person"])
        self.assertEqual(c.get("/ready", headers=self.auth).json()["face_match"], "fake-face")

    def test_unreadable_pictures(self):
        c = self.make(FakeFaceMatcher())
        bad = c.post("/v1/face/match", json={"image_b64": "not base64!", "reference_b64": "eA=="}, headers=self.auth)
        self.assertEqual(bad.status_code, 422)
        junk = c.post("/v1/face/match", json={"image_b64": "eA==", "reference_b64": self.jpeg_b64(1)}, headers=self.auth).json()
        self.assertIsNone(junk["same_person"])
        self.assertIn("could not read", junk["reason"])


class FakeSpeakers:
    def count_speakers(self, audio):
        assert isinstance(audio, bytes) and audio  # the recording itself, not a path: nothing is written to disk
        return 2


@unittest.skipUnless(HAS_FASTAPI, "fastapi is not installed")
class SpeakersEndpointTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from ai.service.app import create_app
        from ai.shared.config import AISettings
        settings = AISettings(service_token="t0ken", service_rate_per_minute=1000)
        self.make = lambda sp: TestClient(create_app(scorer=None, writer=None, voice=None, transcriber=None, settings=settings, tts=None,
                                                     listener_factory=None, speakers=sp, warm_up=False, face_matcher=None))
        self.auth = {"Authorization": "Bearer t0ken"}

    def test_off_unless_configured_and_counts_when_on(self):
        self.assertEqual(self.make(None).post("/v1/speakers", content=b"audio", headers=self.auth).status_code, 404)
        r = self.make(FakeSpeakers()).post("/v1/speakers", content=b"audio", headers=self.auth)
        self.assertEqual((r.status_code, r.json()), (200, {"speakers": 2}))
        self.assertEqual(self.make(FakeSpeakers()).post("/v1/speakers", content=b"audio").status_code, 401)
