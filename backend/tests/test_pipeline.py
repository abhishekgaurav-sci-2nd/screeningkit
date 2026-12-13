import unittest

from app.core import pipeline as p

ROUNDS = ["s", "r1", "r2", "r3", "r4"]


class PipelineTests(unittest.TestCase):
    def test_status_comes_from_the_last_marked_round(self):
        self.assertEqual(p.client_status([("s", "cleared"), ("r1", "cleared"), ("r2", "rejected")]), ("rejected", "r2"))
        self.assertEqual(p.client_status([("s", "selected")]), ("selected", "s"))
        self.assertEqual(p.client_status([("s", "cleared"), ("r1", "backed_out")]), ("backed_out", "r1"))
        self.assertEqual(p.client_status([("s", "cleared"), ("r1", "withdrew")]), ("withdrawn", "r1"))
        self.assertEqual(p.client_status([("s", "cleared"), ("r1", "another_selected")]), ("another_selected", "r1"))

    def test_still_in_the_process_is_other(self):
        self.assertEqual(p.client_status([("s", "cleared"), ("r1", "scheduled")]), ("other", "r1"))
        self.assertEqual(p.client_status([]), ("other", None))
        self.assertEqual(p.client_status([("s", "cleared"), ("r1", "skipped")]), ("other", "s"))  # a skip does not count

    def test_rounds_before_the_last_mark_count_as_skipped(self):
        j = p.journey(ROUNDS, {"r2": "cleared"})
        self.assertEqual([j[r] for r in ROUNDS], ["skipped", "skipped", "cleared", "", ""])
        self.assertEqual(p.journey(ROUNDS, {}), {r: "" for r in ROUNDS})

    def test_tiles_count_per_round(self):
        rows = [("selected", "s"), ("rejected", "r1"), ("rejected", "r1"), ("rejected", "r3"), ("other", None)]
        by = {t["status"]: t for t in p.tiles(rows, ROUNDS)}
        self.assertEqual(by["rejected"]["count"], 3)
        self.assertEqual(by["rejected"]["rounds"], {"s": 0, "r1": 2, "r2": 0, "r3": 1, "r4": 0})
        self.assertEqual(by["selected"]["percent"], 20.0)
        self.assertEqual(by["other"]["rounds"], {})
        self.assertEqual(sum(t["count"] for t in by.values()), 5)


if __name__ == "__main__":
    unittest.main()
