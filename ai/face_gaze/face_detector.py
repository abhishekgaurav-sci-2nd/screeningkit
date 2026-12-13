"""Face detection with MediaPipe Face Landmarker (features F36 and F37).

For each image or video frame it returns how many faces it found and, for the first face, the head and eye
measurements from gaze.compute_metrics. It does not identify anyone and does not judge emotion or appearance.

Needs `mediapipe` and `opencv-python` (pip install -e "./ai[face]"). The model file (about 3.8 MB) is downloaded once into
ai/face_gaze/models/ from the same pinned address the web app uses (frontend/scripts/setup-mediapipe.mjs).

This is the Python version of frontend/lib/faceDetector.ts (the one the live app runs in the browser).
"""
from __future__ import annotations

import os
import time
import urllib.request
from typing import List, Optional

from .gaze import Point, Sample, compute_metrics

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "face_landmarker.task")


def ensure_model(path: str = MODEL_PATH) -> str:
    """Download the model the first time. Returns its path."""
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        print("Downloading the face model (about 3.8 MB) to", path)
        tmp = path + ".part"
        urllib.request.urlretrieve(MODEL_URL, tmp)
        os.replace(tmp, path)
    return path


class FaceDetector:
    """Wraps MediaPipe Face Landmarker. Use detect() for single images, detect_frame() for a video stream."""

    def __init__(self, video: bool = False, model_path: Optional[str] = None, max_faces: int = 2) -> None:
        import mediapipe as mp  # imported here so the rest of ai/ works without mediapipe installed

        self._mp = mp
        vision = mp.tasks.vision
        options = vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=model_path or ensure_model()),
            running_mode=vision.RunningMode.VIDEO if video else vision.RunningMode.IMAGE,
            num_faces=max_faces,  # two is enough to tell "one person" from "more than one"
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)
        self._video = video
        self._last_ms = 0

    def detect(self, rgb) -> Sample:
        """One RGB image (a numpy array, height x width x 3)."""
        if self._video:
            raise ValueError("this detector was created for video: use detect_frame()")
        return self._to_sample(self._landmarker.detect(self._image(rgb)))

    def detect_frame(self, rgb, timestamp_ms: Optional[int] = None) -> Sample:
        """One frame of a video stream. Timestamps must increase, so they are made to."""
        if not self._video:
            raise ValueError("this detector was created for images: use detect()")
        ms = int(timestamp_ms if timestamp_ms is not None else time.monotonic() * 1000)
        ms = max(ms, self._last_ms + 1)
        self._last_ms = ms
        return self._to_sample(self._landmarker.detect_for_video(self._image(rgb), ms))

    def landmarks(self, rgb) -> List[List[Point]]:
        """All faces' landmarks for one image (for drawing or debugging)."""
        result = self._landmarker.detect(self._image(rgb))
        return [[Point(p.x, p.y, p.z) for p in face] for face in result.face_landmarks]

    def close(self) -> None:
        self._landmarker.close()

    def __enter__(self) -> "FaceDetector":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _image(self, rgb):
        import numpy as np

        return self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))

    @staticmethod
    def _to_sample(result) -> Sample:
        faces = len(result.face_landmarks)
        if faces == 0:
            return Sample(0, None)
        first = [Point(p.x, p.y, p.z) for p in result.face_landmarks[0]]
        return Sample(faces, compute_metrics(first))
