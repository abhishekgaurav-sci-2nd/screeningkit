"""Face match with ID: is the person in the selfie the person on the ID photo? SWITCHED OFF.

Uses OpenCV Zoo models with commercial-use licences: YuNet to find the face (MIT) and SFace to compare faces (Apache-2.0).
InsightFace (non-commercial weights) and AWS Rekognition (pay per use) are deliberately not used.

Not connected to the app. Face matching is biometric processing: it needs explicit candidate consent, an alternative for
candidates who decline, short retention of ID images and embeddings, fairness testing across groups, and Legal approval
per region (architecture doc section 8.6). Until then FACE_MATCH_ENABLED stays false and this exists only for evaluation
(python -m ai.face_match.try_it). A match is a signal for a person to review, never an automatic decision.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Optional

from ..shared.config import AISettings
from ..shared.models import model_path

# Pinned to a commit of opencv_zoo (not a moving branch), and every file is checked against its SHA-256 (ai/shared/models.py).
ZOO = "https://github.com/opencv/opencv_zoo/raw/48b10fa505aeb51fbd127fc60a5c660040e823b7/models"
YUNET_URL = ZOO + "/face_detection_yunet/face_detection_yunet_2023mar.onnx"
YUNET_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
SFACE_URL = ZOO + "/face_recognition_sface/face_recognition_sface_2021dec.onnx"
SFACE_SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
WORK_SIDE = 1280  # faces are found and compared on a copy no larger than this
COSINE_SAME_PERSON = 0.363  # SFace's published cosine threshold; to be re-checked on our own fairness test set


@dataclass(frozen=True)
class MatchResult:
    same_person: Optional[bool]  # None when a face was not found in one of the images
    score: Optional[float]       # cosine similarity, higher = more alike
    reason: str


def decide(score: float, threshold: float = COSINE_SAME_PERSON) -> bool:
    return score >= threshold


class FaceMatcher:
    name = "sface"

    def __init__(self, settings: Optional[AISettings] = None, detector=None, recognizer=None) -> None:
        self.settings = settings or AISettings.from_env()
        self._detector, self._recognizer = detector, recognizer
        self._load_lock = threading.Lock()
        self._detect_lock = threading.Lock()

    def _models(self):
        import cv2
        with self._load_lock:  # two first requests must not both download and load
            return self._load_models(cv2)

    def _load_models(self, cv2):
        if self._detector is None:
            self._detector = cv2.FaceDetectorYN.create(model_path("face_detection_yunet_2023mar.onnx", YUNET_URL, self.settings, sha256=YUNET_SHA256), "", (320, 320))
        if self._recognizer is None:
            self._recognizer = cv2.FaceRecognizerSF.create(model_path("face_recognition_sface_2021dec.onnx", SFACE_URL, self.settings, sha256=SFACE_SHA256), "")
        return self._detector, self._recognizer

    def _embedding(self, bgr):
        detector, recognizer = self._models()
        import cv2
        h, w = bgr.shape[:2]
        if max(h, w) > WORK_SIDE:  # a big photo is no more accurate for a face and is much slower
            k = WORK_SIDE / max(h, w)
            bgr = cv2.resize(bgr, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA)
            h, w = bgr.shape[:2]
        with self._detect_lock:  # the detector keeps its input size between the two calls, so one thread at a time
            detector.setInputSize((w, h))
            _, faces = detector.detect(bgr)
        if faces is None or len(faces) == 0:
            return None, 0
        best = max(faces, key=lambda f: f[-1])
        return recognizer.feature(recognizer.alignCrop(bgr, best)), len(faces)

    def match(self, selfie_bgr, id_bgr) -> MatchResult:
        _, recognizer = self._models()
        a, na = self._embedding(selfie_bgr)
        b, nb = self._embedding(id_bgr)
        if a is None or b is None:
            return MatchResult(None, None, "no face found in the %s" % ("selfie" if a is None else "ID photo"))
        import cv2
        score = float(recognizer.match(a, b, cv2.FaceRecognizerSF_FR_COSINE))
        note = " (more than one face in the selfie)" if na > 1 else ""
        return MatchResult(decide(score), round(score, 3), "compared" + note)
