"""Face match decisions (no model): threshold, and missing faces give no decision."""
import unittest

from ai.face_match.matcher import COSINE_SAME_PERSON, FaceMatcher, decide


class FakeRecognizer:
    def alignCrop(self, img, face): return img
    def feature(self, crop): return crop
    def match(self, a, b, kind): return 0.9 if a == b else 0.1


class FakeDetector:
    def setInputSize(self, size): pass
    def detect(self, img): return (None, None) if img == "blank" else (None, [[0, 0, 1, 1, 0.99]])


class Img(str):
    shape = (100, 100, 3)


class MatcherTests(unittest.TestCase):
    def test_threshold(self):
        self.assertTrue(decide(COSINE_SAME_PERSON))
        self.assertFalse(decide(COSINE_SAME_PERSON - 0.01))

    def test_same_different_and_missing_face(self):
        import sys, types
        sys.modules.setdefault("cv2", types.SimpleNamespace(FaceRecognizerSF_FR_COSINE=0))
        m = FaceMatcher(detector=FakeDetector(), recognizer=FakeRecognizer())
        self.assertEqual(m.match(Img("ann"), Img("ann")).same_person, True)
        self.assertEqual(m.match(Img("ann"), Img("bob")).same_person, False)
        r = m.match(Img("ann"), Img("blank"))
        self.assertEqual((r.same_person, r.score, r.reason), (None, None, "no face found in the ID photo"))


if __name__ == "__main__":
    unittest.main()
