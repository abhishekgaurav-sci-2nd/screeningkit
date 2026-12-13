"""Runs the real MediaPipe model. Skipped when mediapipe is not installed (pip install -e "./ai[face]")."""
import importlib.util
import unittest

HAS_MEDIAPIPE = importlib.util.find_spec("mediapipe") is not None and importlib.util.find_spec("numpy") is not None


@unittest.skipUnless(HAS_MEDIAPIPE, "mediapipe is not installed")
class FaceDetectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ai.face_gaze.face_detector import FaceDetector
        cls.FaceDetector = FaceDetector

    def test_blank_image_has_no_face(self):
        import numpy as np
        with self.FaceDetector() as d:
            sample = d.detect(np.full((480, 640, 3), 128, dtype=np.uint8))
        self.assertEqual(sample.faces, 0)
        self.assertIsNone(sample.metrics)

    def test_video_mode_accepts_frames_with_increasing_timestamps(self):
        import numpy as np
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        with self.FaceDetector(video=True) as d:
            self.assertEqual(d.detect_frame(frame, 1000).faces, 0)
            self.assertEqual(d.detect_frame(frame, 1000).faces, 0)  # same timestamp is bumped, not an error

    def test_image_and_video_modes_are_not_mixed(self):
        import numpy as np
        with self.FaceDetector() as d:
            with self.assertRaises(ValueError):
                d.detect_frame(np.zeros((10, 10, 3), dtype=np.uint8))


if __name__ == "__main__":
    unittest.main()
