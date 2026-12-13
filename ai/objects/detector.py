"""Spot a phone, book or second screen in a camera frame (MediaPipe Object Detector, EfficientDet-Lite0, Apache-2.0).

It flags only the objects that matter for a screening; everything else is ignored. A flag is a signal for a reviewer,
never a decision. The same model runs in the candidate's browser (frontend/lib/objectDetector.ts), so video stays on the
device; this Python version is for testing and for checking recordings later.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from ..shared.config import AISettings
from ..shared.models import model_path

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite"
MODEL_SHA256 = "0720bf247bd76e6594ea28fa9c6f7c5242be774818997dbbeffc4da460c723bb"  # the same file the browser serves (frontend/scripts/setup-mediapipe.mjs)
# Only the phone class counts as a phone: a TV remote, a calculator or a mouse must not become "phone on camera".
WATCHED = {"cell phone": "phone", "book": "book", "laptop": "laptop", "tv": "second_screen"}


@dataclass(frozen=True)
class Flag:
    label: str      # phone, book, laptop or second_screen
    score: float
    box: tuple      # x, y, width, height in pixels


def flags_from(detections, threshold: float) -> List[Flag]:
    """MediaPipe detections -> only the watched objects above the threshold, best first."""
    out = []
    for d in detections:
        c = d.categories[0]
        label = WATCHED.get(c.category_name)
        if label and c.score >= threshold:
            b = d.bounding_box
            out.append(Flag(label, round(float(c.score), 3), (b.origin_x, b.origin_y, b.width, b.height)))
    return sorted(out, key=lambda f: -f.score)


class ObjectDetector:
    def __init__(self, settings: Optional[AISettings] = None, detector=None) -> None:
        self.settings = settings or AISettings.from_env()
        self._detector = detector

    def _load(self):
        if self._detector is None:
            import mediapipe as mp
            vision = mp.tasks.vision
            options = vision.ObjectDetectorOptions(
                base_options=mp.tasks.BaseOptions(model_asset_path=model_path("efficientdet_lite0.tflite", MODEL_URL, self.settings, sha256=MODEL_SHA256)),
                running_mode=vision.RunningMode.IMAGE, max_results=10, score_threshold=0.2)
            self._detector = vision.ObjectDetector.create_from_options(options)
        return self._detector

    def detect(self, rgb) -> List[Flag]:
        import mediapipe as mp
        import numpy as np
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        return flags_from(self._load().detect(image).detections, self.settings.object_score_threshold)
