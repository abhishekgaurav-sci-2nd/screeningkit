import unittest

from ai.answer_scoring.evidence import find_span, verify_evidence


class EvidenceTests(unittest.TestCase):
    T = "So I would add a cache in front of the database, because reads dominate. It's the simplest fix."

    def test_span_is_found_in_original_text(self):
        s, e = find_span(self.T, "add a cache in front of the DATABASE")
        self.assertEqual(self.T[s:e], "add a cache in front of the database")

    def test_punctuation_and_curly_apostrophe(self):
        s, e = find_span(self.T, "It’s the simplest fix")
        self.assertEqual(self.T[s:e], "It's the simplest fix")

    def test_invented_quote_rejected(self):
        r = verify_evidence(self.T, ["add a cache in front of the database", "we should shard the table by tenant"])
        self.assertEqual(len(r.verified), 1)
        self.assertEqual(r.rejected[0]["reason"], "not_in_transcript")
        self.assertTrue(r.needs_review)

    def test_short_quote_rejected_and_no_evidence_needs_review(self):
        r = verify_evidence(self.T, ["a cache"])
        self.assertEqual(r.rejected[0]["reason"], "too_short")
        self.assertTrue(r.needs_review)

    def test_all_verified_no_review(self):
        self.assertFalse(verify_evidence(self.T, ["because reads dominate"]).needs_review)


if __name__ == "__main__":
    unittest.main()
