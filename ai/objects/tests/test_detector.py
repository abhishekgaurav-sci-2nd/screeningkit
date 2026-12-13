"""Object flags: only phone, book, laptop and second screen above the threshold (fake detections, no model)."""
import unittest
from types import SimpleNamespace as NS

from ai.objects.detector import flags_from


def det(name, score):
    return NS(categories=[NS(category_name=name, score=score)], bounding_box=NS(origin_x=1, origin_y=2, width=3, height=4))


class FlagTests(unittest.TestCase):
    def test_only_watched_objects_above_the_threshold(self):
        flags = flags_from([det("person", 0.99), det("cell phone", 0.81), det("book", 0.4), det("tv", 0.62), det("cup", 0.9)], 0.5)
        self.assertEqual([(f.label, f.score) for f in flags], [("phone", 0.81), ("second_screen", 0.62)])
        self.assertEqual(flags[0].box, (1, 2, 3, 4))

    def test_a_tv_remote_is_not_a_phone(self):
        self.assertEqual(flags_from([det("remote", 0.95), det("mouse", 0.9), det("cell phone", 0.6)], 0.5)[0].label, "phone")
        self.assertEqual([f.label for f in flags_from([det("remote", 0.95)], 0.5)], [])

    def test_nothing_watched(self):
        self.assertEqual(flags_from([det("person", 0.9)], 0.5), [])


if __name__ == "__main__":
    unittest.main()
