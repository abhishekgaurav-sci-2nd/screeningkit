"""The backend's AI service client, tested against the real AI service app (ai/service) running in memory with fake
models. Covers the contract between the two, the safe fallbacks when the service is down, and the startup switch."""
import json
import shutil
import tempfile
import unittest

import httpx
from fastapi.testclient import TestClient

from ai.answer_scoring.scorer import LLMScorer
from ai.question_writer.writer import AdaptiveError, Exchange, LLMQuestionWriter, RoleBrief
from ai.service.app import create_app as create_ai_service
from ai.shared.config import AISettings
from ai.speech_to_text.transcribe import Transcriber
from ai.testing import FakeBucket, FakePolly, FakeTranscribeClient
from ai.voice.polly import PollyVoice
from app.ai_client import AIServiceClient, AIServiceError, RemoteQuestionWriter, RemoteScorer, RemoteTranscriber, RemoteVoice
from app.config import Config
from app.core.questions import Question

RUBRIC = ["Names no concrete step", "Names a step but no reason", "Clear steps with reasons", "Clear steps, trade-offs and metrics"]
BRIEF = RoleBrief("Backend engineer", 2, ("python", "sql"), "Build REST services.", "")
TOKEN = "x" * 40


def fake_model(prompt, max_tokens=None, temperature=None):
    if "You are scoring one answer" in prompt:
        return json.dumps({"rating": 8, "rationale": "Clear method.", "evidence": ["I would profile it first"]})
    if "written knowledge round" in prompt:
        return json.dumps({"mcq": [{"question": "Which index type is the PostgreSQL default?", "skill": "sql",
                                    "options": ["Hash", "B-tree", "GIN", "BRIN"], "correct_index": 1}],
                           "theory": [{"question": "Explain how you would find a slow API endpoint.", "skill": "python", "rubric": RUBRIC}]})
    first = "first scenario question" in prompt
    return json.dumps({"question": "A nightly load got twice as slow. How would you find out why?", "skill": "sql", "rubric": RUBRIC,
                       "difficulty": 3 if first else 2, "assessment": "none" if first else "weak",
                       "move": "start" if first else "easier", "reason": "fake"})


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ai-client-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        service = create_ai_service(
            scorer=LLMScorer(fake_model, "bedrock:fake"), writer=LLMQuestionWriter(fake_model, "bedrock:fake"),
            voice=PollyVoice("Kajal", "neural", "ap-south-1", self.tmp, client=FakePolly()),
            transcriber=Transcriber("bkt", "media/", "en-IN", "r", client=FakeTranscribeClient(), s3=FakeBucket()),
            settings=AISettings(service_token=TOKEN, service_rate_per_minute=1000))
        self.http = TestClient(service)
        self.client = AIServiceClient("http://testserver", TOKEN, http=self.http)

    def down(self):
        def refuse(request):
            raise httpx.ConnectError("connection refused")
        return AIServiceClient("http://ai:8100", TOKEN, http=httpx.Client(transport=httpx.MockTransport(refuse)), retry_delay=0)

    # --- scoring
    def test_scorer_round_trip_and_meta(self):
        s = RemoteScorer(self.client)
        self.assertEqual((s.name, s.version, s.is_placeholder), ("bedrock:fake", "1", False))
        q = Question(id="py-1", text="How would you fix a slow job?", skill="python", level=2, rubric=tuple(RUBRIC))
        got = s.score(q, "I would profile it first because guessing wastes time.")
        self.assertEqual((got.rating, got.evidence, got.needs_review), (8, ["I would profile it first"], False))

    def test_empty_answer_is_not_sent(self):
        got = RemoteScorer(self.down()).score(Question(id="q", text="Q?", skill="x", level=1, rubric=()), "   ")
        self.assertEqual((got.rating, got.rationale), (0, "No response."))

    def test_service_down_sends_the_answer_to_a_person(self):
        s = RemoteScorer(self.down())
        got = s.score(Question(id="q", text="Q?", skill="x", level=1, rubric=tuple(RUBRIC)), "An answer.")
        self.assertEqual((got.rating, got.needs_review), (None, True))
        self.assertEqual(s.name, "ai-service (unreachable)")

    def test_wrong_token_is_refused_and_falls_back(self):
        bad = AIServiceClient("http://testserver", "wrong-token", http=self.http)
        with self.assertRaises(AIServiceError):
            bad.ready()
        got = RemoteScorer(bad).score(Question(id="q", text="Q?", skill="x", level=1, rubric=tuple(RUBRIC)), "An answer.")
        self.assertIsNone(got.rating)

    # --- question writer
    def test_writer_returns_backend_questions(self):
        w = RemoteQuestionWriter(self.client)
        qs = w.knowledge_round(BRIEF, 1, 1)
        self.assertTrue(all(type(q) is Question for q in qs))
        self.assertEqual([(q.type, q.answer) for q in qs], [("mcq", (1,)), ("theory", ())])
        first, decision = w.first_scenario(BRIEF)
        self.assertEqual((type(first), decision["move"]), (Question, "start"))
        nxt, decision = w.next_scenario(BRIEF, [Exchange(first, "I would restart it.", 3)])
        self.assertEqual((nxt.type, decision["assessment"], decision["move"], decision["difficulty"]), ("scenario", "weak", "same", 3))  # a weak answer: the same level, never easier

    def test_writer_failure_raises_adaptive_error(self):
        with self.assertRaises(AdaptiveError):
            RemoteQuestionWriter(self.down()).first_scenario(BRIEF)

    # --- voice and transcribe
    def test_voice_and_transcribe(self):
        self.assertEqual(RemoteVoice(self.client).audio("Hello there"), b"MP3:Hello there")
        t = RemoteTranscriber(self.client)
        t.start("a" * 32, 0)
        self.assertIn("slow query log", t.fetch("a" * 32, 0))
        with self.assertRaises(AIServiceError):
            RemoteVoice(self.down()).audio("Hello")


class StartupTests(unittest.TestCase):
    def test_production_needs_a_strong_token_with_the_service(self):
        base = {"APP_ENV": "production", "DATABASE_URL": "postgresql://u:p@h/d", "SECRET_KEY": "s" * 40,
                "PISTON_URL": "http://piston:2000", "AI_SERVICE_URL": "http://ai:8100"}
        with self.assertRaisesRegex(ValueError, "AI_SERVICE_TOKEN"):
            Config.from_env(base)
        self.assertEqual(Config.from_env({**base, "AI_SERVICE_TOKEN": TOKEN}).ai_service_url, "http://ai:8100")
        with self.assertRaisesRegex(ValueError, "http"):
            Config.from_env({"APP_ENV": "test", "AI_SERVICE_URL": "ai:8100"})

    def test_switch_picks_remote_objects_only_when_the_url_is_set(self):
        from app import main
        d = tempfile.mkdtemp(prefix="ai-switch-")
        self.addCleanup(shutil.rmtree, d, True)
        remote = Config.from_env({"APP_ENV": "test", "DATA_DIR": d, "AI_SERVICE_URL": "http://ai:8100", "VOICE_BACKEND": "polly"})
        writer, voice, transcriber = main._build_ai(remote, demo=False)
        self.assertEqual((type(writer).__name__, type(voice).__name__, transcriber), ("RemoteQuestionWriter", "RemoteVoice", None))
        self.assertEqual(main._build_ai(remote, demo=True), (None, None, None))  # the demo sandbox never calls AI
        local = Config.from_env({"APP_ENV": "test", "DATA_DIR": d, "BEDROCK_MODEL_ID": ""})
        self.assertIsNone(main._ai_client(local))
        self.assertEqual(main._build_ai(local, demo=False), (None, None, None))  # nothing set up: same as before


class RetryTests(unittest.TestCase):
    """The client repeats a call only when repeating is safe."""

    def client(self, handler):
        self.calls = 0

        def counted(request):
            self.calls += 1
            return handler(self.calls)

        return AIServiceClient("http://ai:8100", TOKEN, http=httpx.Client(transport=httpx.MockTransport(counted)), retry_delay=0)

    def test_busy_and_slow_down_answers_are_tried_again(self):
        c = self.client(lambda n: httpx.Response(503 if n == 1 else 429 if n == 2 else 200, json={"ok": True}))
        self.assertEqual(c.request("POST", "/v1/score", {}).json(), {"ok": True})
        self.assertEqual(self.calls, 3)

    def test_it_gives_up_after_three_tries(self):
        c = self.client(lambda n: httpx.Response(503, json={}))
        with self.assertRaises(AIServiceError):
            c.request("POST", "/v1/score", {})
        self.assertEqual(self.calls, 3)

    def test_a_refused_or_wrong_token_is_not_repeated(self):
        for status in (400, 401, 404, 422, 500):
            c = self.client(lambda n, status=status: httpx.Response(status, json={}))
            with self.assertRaises(AIServiceError):
                c.request("POST", "/v1/score", {})
            self.assertEqual(self.calls, 1, status)

    def test_a_timeout_while_waiting_for_the_answer_is_not_repeated(self):
        def slow(n):
            raise httpx.ReadTimeout("the model is still running")
        c = self.client(slow)
        with self.assertRaises(AIServiceError):
            c.request("POST", "/v1/questions/knowledge", {})
        self.assertEqual(self.calls, 1)  # a second call would only double the wait and the cost

    def test_a_service_that_cannot_be_reached_is_tried_three_times(self):
        def refuse(n):
            raise httpx.ConnectError("connection refused")
        c = self.client(refuse)
        with self.assertRaises(AIServiceError):
            c.request("GET", "/ready")
        self.assertEqual(self.calls, 3)



if __name__ == "__main__":
    unittest.main()
