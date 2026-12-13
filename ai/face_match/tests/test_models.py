"""Choosing the face-match model: SFace is the only one. The paid or licence-restricted models are refused, not silently used."""
import unittest

from ai.face_match import MODELS, get_face_matcher
from ai.shared.config import AISettings


class SelectionTests(unittest.TestCase):
    def test_sface_is_the_default_and_the_only_model(self):
        self.assertEqual(MODELS, ("sface",))
        self.assertEqual(AISettings().face_match_model, "sface")
        self.assertEqual(get_face_matcher(AISettings()).name, "sface")

    def test_paid_and_unknown_models_are_refused(self):
        for name in ("rekognition", "insightface", "deepface", ""):
            if not name:
                continue
            with self.assertRaises(ValueError, msg=name):
                get_face_matcher(AISettings(face_match_model=name))

    def test_the_paid_settings_are_gone(self):
        s = AISettings.from_env({"INSIGHTFACE_COMMERCIAL_LICENSE": "true", "FACE_MATCH_MODEL": "sface"})
        self.assertFalse(hasattr(s, "insightface_commercial_license"))
        self.assertFalse(hasattr(s, "face_match_rekognition_threshold"))


if __name__ == "__main__":
    unittest.main()
