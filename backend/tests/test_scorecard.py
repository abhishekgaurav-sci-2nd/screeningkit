import json
import unittest

from app.core.coding import CodingRound, tasks_for
from app.core.interview import Interview
from app.core.questions import select_questions
from app.core.runner import TestResult
from app.core.scorecard_service import assemble, score_session, validate_override
from ai.answer_scoring.scorer import LLMScorer, PlaceholderScorer
from app.core.settings import Settings

STRONG = ("I would reproduce it and measure first because guessing wastes time. Then I would isolate the cause, fix the "
          "root cause, and add a regression test and monitoring so it cannot return.")


def reply(rating=3, rationale="Clear method.", evidence=None):
    return json.dumps({"rating": rating, "rationale": rationale, "evidence": evidence if evidence is not None else []})


def interview_with(answers):
    iv = Interview(select_questions(["python", "sql"], 4), Settings())
    iv.start()
    t = 0.0
    for text in answers:
        iv.open_window(t)
        iv.submit(t + 10, text, "typed")
        t += 100
    return iv


class FakeRunner:
    def run(self, code, fn, tests):
        return [TestResult(i, i < 3, t.hidden) for i, t in enumerate(tests)]


class ScorecardServiceTests(unittest.TestCase):
    settings = Settings()

    def test_scores_answered_questions_only_and_verifies_evidence(self):
        iv = interview_with([STRONG, "short"])  # 2 of 4 answered
        scorer = LLMScorer(lambda p: reply(4, "Strong", ["I would reproduce it and measure first", "invented quote not in the answer"]), "fake")
        base = score_session(iv, None, scorer, self.settings)
        self.assertEqual(len(base["items"]), 2)
        first = base["items"][0]
        self.assertEqual(len(first["evidence"]), 1)
        self.assertEqual(first["rejected_evidence"], 1)
        self.assertTrue(first["needs_review"])  # an invented quote makes the rating a review item
        self.assertEqual(STRONG[first["evidence"][0]["start"]:first["evidence"][0]["end"]], first["evidence"][0]["quote"])
        card = assemble(base, {}, self.settings, 4)
        self.assertEqual((card["interview_answered"], card["interview_total"]), (2, 4))
        self.assertTrue(card["needs_review"])

    def test_coding_adds_a_weighted_rating_from_hidden_tests(self):
        iv = interview_with([STRONG])
        coding = CodingRound(tasks_for("abc", 3), 2, 1800, 300, FakeRunner())
        coding.start(0)
        first = coding.order[0]
        coding.save(5, first, "code")
        coding.set_final(6, [first])
        coding.submit(10)  # FakeRunner passes the first 3 of the tests
        base = score_session(iv, coding, PlaceholderScorer(), self.settings)
        item = base["items"][-1]
        self.assertEqual((item["kind"], item["dimension"], item["weight"]), ("coding", "Code quality", 2.0))
        sub = coding.work[first].submission
        hp, ht = sub.hidden_passed, sub.hidden_total
        self.assertEqual(item["model_rating"], round(10 * hp / ht, 2))
        self.assertEqual(item["max_rating"], 10)

    def test_override_replaces_the_rating_and_clears_the_review_flag(self):
        iv = interview_with([STRONG])
        base = score_session(iv, None, LLMScorer(lambda p: reply(2, "ok", ["invented"]), "fake"), self.settings)
        plain = assemble(base, {}, self.settings, 4)
        qid = plain["items"][0]["question_id"]
        self.assertTrue(plain["needs_review"])
        overridden = assemble(base, {qid: {"rating": 4, "reviewer": "Meera", "note": "Checked the audio"}}, self.settings, 4)
        self.assertEqual(overridden["items"][0]["rating"], 4)
        self.assertEqual(overridden["items"][0]["model_rating"], 2)  # the model's rating stays on record
        self.assertFalse(overridden["needs_review"])
        self.assertGreater(overridden["total"], plain["total"])

    def test_unscored_answer_stays_out_of_the_total_until_a_person_rates_it(self):
        iv = interview_with([STRONG])
        base = score_session(iv, None, LLMScorer(lambda p: "garbage", "fake"), self.settings)
        card = assemble(base, {}, self.settings, 4)
        self.assertIsNone(card["items"][0]["rating"])
        self.assertEqual(card["total"], 0.0)
        self.assertTrue(card["needs_review"])
        qid = card["items"][0]["question_id"]
        rated = assemble(base, {qid: {"rating": 8, "reviewer": "Meera", "note": "Rated by hand"}}, self.settings, 4)
        self.assertEqual(rated["total"], 80.0)

    def test_band_comes_from_settings(self):
        iv = interview_with([STRONG])
        base = score_session(iv, None, LLMScorer(lambda p: reply(10, "x", ["I would reproduce it and measure first"]), "fake"), self.settings)
        self.assertEqual(assemble(base, {}, self.settings, 4)["band"], "Strong")

    def test_validate_override(self):
        self.assertEqual(validate_override(3, "Meera", "note"), 3)
        for bad in (11, -1, 2.5, True, "3"):
            with self.assertRaises(ValueError):
                validate_override(bad, "Meera", "note")
        self.assertEqual(validate_override(10, "Meera", "note"), 10)
        with self.assertRaises(ValueError):
            validate_override(5, "Meera", "note", max_rating=4)  # a scorecard saved on the older 0 to 4 scale keeps that limit
        with self.assertRaises(ValueError):
            validate_override(3, "", "note")
        with self.assertRaises(ValueError):
            validate_override(3, "Meera", "  ")


if __name__ == "__main__":
    unittest.main()
