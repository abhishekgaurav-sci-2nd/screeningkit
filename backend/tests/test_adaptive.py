"""The backend's side of the AI question writer: questions come back as the backend's own Question.
The writer's prompts, parsing and retries are tested in ai/question_writer/tests/test_writer.py."""
import json
import os
import unittest
from unittest import mock

from ai.question_writer import writer as ai_writer
from app.core.adaptive import AdaptiveError, LLMQuestionWriter, RoleBrief, build_writer, to_question
from app.core.questions import LEVEL_LABELS, Question

BRIEF = RoleBrief(title="Backend engineer", level=2, skills=("Python", "SQL"), job_description="Build REST services.", notes="")
RUBRIC = ["Names no concrete step", "Names a step but no reason", "Clear steps with reasons", "Clear steps, trade-offs and metrics"]


def reply(_prompt, max_tokens=None, temperature=None):
    return json.dumps({"mcq": [{"question": "Which statement about Python generators is correct?", "skill": "python",
                                "options": ["A", "B", "C", "D"], "correct_index": 2}],
                       "theory": [{"question": "Explain how you would find a slow SQL query.", "skill": "sql", "rubric": RUBRIC}]})


class AdapterTests(unittest.TestCase):
    def test_questions_come_back_as_the_backends_question(self):
        qs = LLMQuestionWriter(reply, "fake").knowledge_round(BRIEF, 1, 1)
        self.assertTrue(all(type(q) is Question for q in qs))
        self.assertEqual([(q.type, q.answer, q.status) for q in qs], [("mcq", (2,), "approved"), ("theory", (), "approved")])

    def test_conversion_keeps_every_field(self):
        w = ai_writer.WrittenQuestion("ad-1", "Q text here", "sql", 3, tuple(RUBRIC), "scenario", "c", (), (), 1.5, "approved")
        q = to_question(w)
        self.assertEqual(tuple(getattr(q, f) for f in Question.__dataclass_fields__), tuple(getattr(w, f) for f in Question.__dataclass_fields__))

    def test_level_wording_matches_the_question_bank(self):
        self.assertEqual(ai_writer.LEVEL_LABELS, LEVEL_LABELS)

    def test_errors_are_the_same_class(self):
        self.assertIs(AdaptiveError, ai_writer.AdaptiveError)

    def test_built_writer_returns_backend_questions(self):
        import ai.shared.llm as llm
        with mock.patch.dict(os.environ, {"BEDROCK_MODEL_ID": "fake-model"}), mock.patch.object(llm, "bedrock_complete", reply):
            writer = build_writer()
            self.assertIsNotNone(writer)
            self.assertTrue(all(type(q) is Question for q in writer.knowledge_round(BRIEF, 1, 1)))

    def test_no_writer_without_a_model(self):
        with mock.patch.dict(os.environ, {"BEDROCK_MODEL_ID": ""}):
            self.assertIsNone(build_writer())


if __name__ == "__main__":
    unittest.main()
