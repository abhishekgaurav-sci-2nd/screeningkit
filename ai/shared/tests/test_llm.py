"""The language-model switch: Bedrock (default) or any OpenAI-compatible server (open models via Ollama, vLLM...)."""
import importlib.util
import json
import os
import unittest
from unittest import mock

from ai.shared import llm
from ai.shared.config import AISettings

HAS_HTTPX = importlib.util.find_spec("httpx") is not None
OPENAI_ENV = {"LLM_PROVIDER": "openai", "LLM_BASE_URL": "http://ollama:11434", "LLM_MODEL": "llama3.1:8b", "BEDROCK_MODEL_ID": ""}


class SettingsTests(unittest.TestCase):
    def test_provider_settings_and_labels(self):
        b = AISettings.from_env({"BEDROCK_MODEL_ID": "global.anthropic.claude-sonnet-5-5"})
        self.assertEqual((b.llm_provider, b.llm_enabled, b.llm_label), ("bedrock", True, "bedrock:global.anthropic.claude-sonnet-5-5"))
        o = AISettings.from_env({**OPENAI_ENV, "LLM_BASE_URL": "http://ollama:11434/"})
        self.assertEqual((o.llm_enabled, o.llm_label, o.llm_base_url, o.bedrock_enabled), (True, "openai:llama3.1:8b", "http://ollama:11434", False))
        self.assertFalse(AISettings.from_env({"LLM_PROVIDER": "openai", "LLM_BASE_URL": "http://x"}).llm_enabled)  # no model
        self.assertFalse(AISettings.from_env({}).llm_enabled)


@unittest.skipUnless(HAS_HTTPX, "httpx is not installed")
class OpenAICompatibleTests(unittest.TestCase):
    def test_request_shape_and_reply(self):
        import httpx
        seen = {}

        def handler(request):
            seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers.get("authorization"), json.loads(request.content)
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"rating": 7}'}}]})

        s = AISettings.from_env({**OPENAI_ENV, "LLM_API_KEY": "k"})
        out = llm.openai_complete("Rate this.", max_tokens=300, temperature=0.5, settings=s, http=httpx.Client(transport=httpx.MockTransport(handler)))
        self.assertEqual(out, '{"rating": 7}')
        self.assertEqual(seen["url"], "http://ollama:11434/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer k")
        self.assertEqual((seen["body"]["model"], seen["body"]["max_tokens"], seen["body"]["temperature"]), ("llama3.1:8b", 300, 0.5))
        self.assertEqual(seen["body"]["messages"], [{"role": "user", "content": "Rate this."}])

    def test_scorer_and_writer_use_the_open_model(self):
        from ai.answer_scoring.scorer import LLMScorer, get_scorer
        from ai.question_writer.writer import build_writer
        reply = json.dumps({"rating": 6, "rationale": "Clear.", "evidence": ["I would profile it"]})
        with mock.patch.dict(os.environ, OPENAI_ENV), mock.patch.object(llm, "openai_complete", return_value=reply) as call:
            scorer = get_scorer()
            self.assertIsInstance(scorer, LLMScorer)
            self.assertEqual((scorer.name, scorer.is_placeholder), ("openai:llama3.1:8b", False))
            q = type("Q", (), {"id": "q", "text": "How would you fix it?", "rubric": ("a", "b", "c", "d")})()
            self.assertEqual(scorer.score(q, "I would profile it first.").rating, 6)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(build_writer().name, "openai:llama3.1:8b")

    def test_nothing_configured_means_placeholder(self):
        from ai.answer_scoring.scorer import get_scorer
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "openai", "LLM_BASE_URL": "", "LLM_MODEL": "", "BEDROCK_MODEL_ID": ""}):
            self.assertTrue(get_scorer().is_placeholder)


if __name__ == "__main__":
    unittest.main()
