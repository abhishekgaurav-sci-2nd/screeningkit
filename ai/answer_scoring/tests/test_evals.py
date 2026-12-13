import json
import os
import tempfile
import unittest

from ai.answer_scoring.evals.run_eval import (DATASET, CaseResult, EvalCase, EvalQuestion, band, evaluate, load_dataset,
                                              main, summarize)
from ai.answer_scoring.scorer import LLMScorer

Q = EvalQuestion("q", "Explain how you would find and fix a memory leak.", ("none", "tool", "method", "monitoring"))


def case(cid, rating, answer="I would profile memory growth and fix the root cause of the leak."):
    return EvalCase(cid, Q, answer, rating, "SME")


def fixed(rating):
    """A fake model that always gives this rating and quotes the answer."""
    return LLMScorer(lambda prompt: json.dumps({"rating": rating, "rationale": "fake", "evidence": ["fix the root cause"]}), "fake")


class BandTests(unittest.TestCase):
    def test_bands_match_the_scoring_prompt(self):
        self.assertEqual([band(r) for r in range(11)], [0, 1, 1, 1, 2, 2, 3, 3, 3, 4, 4])


class SummaryTests(unittest.TestCase):
    def test_agreement_error_and_bias(self):
        cases = [case("a", 5), case("b", 5), case("c", 5), case("d", 5)]
        results = [CaseResult("a", 5, 5, "", 1, 0, False), CaseResult("b", 5, 6, "", 1, 0, False),
                   CaseResult("c", 5, 8, "", 0, 1, True), CaseResult("d", 5, None, "", 0, 0, True)]
        s = summarize(results, cases)
        self.assertEqual((s.cases, s.scored, s.unscored), (4, 3, 1))
        self.assertAlmostEqual(s.exact, 1 / 3)
        self.assertAlmostEqual(s.within_1, 2 / 3)
        self.assertAlmostEqual(s.mean_abs_error, 4 / 3)
        self.assertAlmostEqual(s.bias, 4 / 3)  # the scorer rates higher than people
        self.assertAlmostEqual(s.band_agreement, 1 / 3)  # human 5 is "basic"; model 5 is too, 6 and 8 are "good"
        self.assertEqual(s.rejected_quotes, 1)
        self.assertEqual(s.confusion["2 basic"]["3 good"], 2)

    def test_nothing_scored_gives_zeros_not_a_crash(self):
        s = summarize([CaseResult("a", 5, None, "", 0, 0, True)], [case("a", 5)])
        self.assertEqual((s.scored, s.within_1, s.mean_abs_error), (0, 0, 0))


class EvaluateTests(unittest.TestCase):
    def test_runs_the_scorer_and_checks_its_quotes(self):
        results = evaluate([case("a", 7), case("b", 0, answer="")], fixed(7))
        self.assertEqual([(r.id, r.model_rating) for r in results], [("a", 7), ("b", 0)])  # empty answer: 0, no model call
        self.assertEqual(results[0].verified_quotes, 1)


class DatasetTests(unittest.TestCase):
    def write(self, rows):
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        with os.fdopen(fd, "w") as fh:
            fh.write("\n".join(rows))
        self.addCleanup(os.remove, path)
        return path

    def test_the_shipped_dataset_is_valid(self):
        cases = load_dataset(DATASET)
        self.assertGreaterEqual(len(cases), 10)
        self.assertTrue(all(0 <= c.human_rating <= 10 for c in cases))

    def test_bad_rows_are_refused_with_the_line_number(self):
        good = {"id": "x", "question": "Q?", "rubric": ["a", "b", "c", "d"], "answer": "A", "human_rating": 5, "rated_by": "SME"}
        for bad, message in [({**good, "human_rating": 11}, "0 to 10"), ({**good, "human_rating": 4.5}, "whole number"),
                             ({**good, "rubric": ["a", "b"]}, "exactly 4"), ({"id": "x"}, "line 1")]:
            with self.assertRaisesRegex(ValueError, message):
                load_dataset(self.write([json.dumps(bad)]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            load_dataset(self.write([json.dumps(good), json.dumps(good)]))

    def test_the_command_fails_when_agreement_is_too_low(self):
        path = self.write([json.dumps({"id": "x", "question": "Q?", "rubric": ["a", "b", "c", "d"], "answer": "",
                                       "human_rating": 9, "rated_by": "SME"})])
        saved = os.environ.pop("BEDROCK_MODEL_ID", None)  # placeholder scorer: an empty answer scores 0, far from 9
        try:
            with open(os.devnull, "w") as null:
                import contextlib
                with contextlib.redirect_stdout(null):
                    self.assertEqual(main(["--dataset", path, "--fail-under", "0.8"]), 1)
                    self.assertEqual(main(["--dataset", path]), 0)
        finally:
            if saved is not None:
                os.environ["BEDROCK_MODEL_ID"] = saved


if __name__ == "__main__":
    unittest.main()
