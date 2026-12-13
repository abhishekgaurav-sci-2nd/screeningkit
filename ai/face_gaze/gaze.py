"""Gaze and presence logic for the camera checks (features F36 and F37).

Pure functions and a small state machine, so it is tested without a camera. The face landmarks come from MediaPipe
Face Landmarker (478 points, with irises), see face_detector.py.

What this can and cannot do: webcam gaze estimation tells "looking at the screen" from "looking well away". It cannot
tell which word someone is reading. Thresholds are PLACEHOLDERS to tune on pilot data. Every look-away becomes an
event; the server counts it, warns the candidate, and a person reviews.

This is the Python version of frontend/lib/gaze.ts (the one the live app runs in the browser). Same numbers, same
behaviour: keep the two in step until one replaces the other.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import List, Optional, Sequence


@dataclass(frozen=True)
class Point:
    x: float
    y: float
    z: float = 0.0


@dataclass(frozen=True)
class Metrics:
    yaw: float  # 0 when the head faces the camera, grows as it turns
    pitch: float  # position of the nose between the eye line and the chin
    iris_x: Optional[float]  # 0.5 when the irises are centred in the eyes, None when unreliable (blink, no iris points)


@dataclass(frozen=True)
class Sample:
    """What the detector saw in one frame. A frame with nothing detected is passed as None."""

    faces: int
    metrics: Optional[Metrics]


@dataclass(frozen=True)
class GazeConfig:
    yaw: float = 0.14  # allowed head-turn change from the calibrated baseline
    pitch: float = 0.12  # allowed head up/down change
    iris: float = 0.12  # allowed iris shift, as a share of eye width
    min_away_seconds: float = 3  # a look-away shorter than this is ignored
    repeat_seconds: float = 10  # while still away, report again this often
    grace_seconds: float = 0.6  # a brief return (a blink or a flicker) does not end the episode
    no_face_seconds: float = 3
    smoothing: int = 4  # number of samples averaged


DEFAULT_GAZE = GazeConfig()


@dataclass(frozen=True)
class Baseline:
    yaw: float
    pitch: float
    iris_x: Optional[float]


@dataclass(frozen=True)
class TrackerEvent:
    type: str  # "looking_away", "no_face" or "multi_face"
    duration: float


# MediaPipe face mesh indices (the same layout is used by Face Landmarker).
NOSE, CHEEK_L, CHEEK_R, CHIN = 1, 234, 454, 152
R_EYE = (33, 133, 468)  # (outer corner, inner corner, iris centre); the person's right eye is on the image left
L_EYE = (362, 263, 473)
R_EYE_TOP, R_EYE_BOTTOM, L_EYE_TOP, L_EYE_BOTTOM = 159, 145, 386, 374
MIN_EYE_OPENNESS = 0.12  # below this an eye counts as closed (a blink) and the iris position is ignored


def compute_metrics(lm: Sequence[Point]) -> Optional[Metrics]:
    """Head turn, head tilt and iris position from one face's landmarks. None when the landmarks are unusable."""
    if len(lm) < 468:
        return None
    width = lm[CHEEK_R].x - lm[CHEEK_L].x
    eye_mid_y = (lm[R_EYE[0]].y + lm[R_EYE[1]].y + lm[L_EYE[0]].y + lm[L_EYE[1]].y) / 4
    face_drop = lm[CHIN].y - eye_mid_y
    if abs(width) < 1e-6 or abs(face_drop) < 1e-6:
        return None
    yaw = (lm[NOSE].x - (lm[CHEEK_L].x + lm[CHEEK_R].x) / 2) / width
    pitch = (lm[NOSE].y - eye_mid_y) / face_drop

    iris_x = None
    if len(lm) >= 478:
        def ratio(eye):
            left, right, iris = eye
            return (lm[iris].x - lm[left].x) / (lm[right].x - lm[left].x)

        def openness(top, bottom, eye):
            return (lm[bottom].y - lm[top].y) / abs(lm[eye[1]].x - lm[eye[0]].x)

        # Skip frames where an eye is nearly closed (a blink), because the iris position is unreliable then.
        if (openness(R_EYE_TOP, R_EYE_BOTTOM, R_EYE) > MIN_EYE_OPENNESS
                and openness(L_EYE_TOP, L_EYE_BOTTOM, L_EYE) > MIN_EYE_OPENNESS):
            iris_x = (ratio(R_EYE) + ratio(L_EYE)) / 2
    return Metrics(yaw, pitch, iris_x)


def calibrate(samples: Sequence[Optional[Sample]], min_samples: int = 8) -> Optional[Baseline]:
    """The median of samples taken while the candidate looks at the screen. Needs enough single-face frames."""
    good = [s.metrics for s in samples if s is not None and s.faces == 1 and s.metrics is not None]
    if len(good) < min_samples:
        return None
    iris = [m.iris_x for m in good if m.iris_x is not None]
    return Baseline(yaw=median(m.yaw for m in good), pitch=median(m.pitch for m in good),
                    iris_x=median(iris) if len(iris) >= min_samples / 2 else None)


def is_looking_away(m: Metrics, b: Baseline, cfg: GazeConfig = DEFAULT_GAZE) -> bool:
    if abs(m.yaw - b.yaw) > cfg.yaw:
        return True
    if abs(m.pitch - b.pitch) > cfg.pitch:
        return True
    if m.iris_x is not None and b.iris_x is not None and abs(m.iris_x - b.iris_x) > cfg.iris:
        return True
    return False


class GazeTracker:
    """Turns a stream of samples into events. Feed it one sample at a time with the time in seconds."""

    def __init__(self, cfg: GazeConfig, baseline: Baseline) -> None:
        self.cfg = cfg
        self.baseline = baseline
        self._window: List[Metrics] = []
        self._away_since: Optional[float] = None
        self._last_seen_away: Optional[float] = None
        self._next_report_at = 0.0
        self._reports = 0
        self._no_face_since: Optional[float] = None
        self._no_face_reported = False
        self._multi_since: Optional[float] = None
        self._multi_reported = False

    def update(self, now: float, sample: Optional[Sample]) -> List[TrackerEvent]:
        """Returns the events that became due at time `now`."""
        events: List[TrackerEvent] = []
        faces = sample.faces if sample is not None else 0

        # Nobody in view: log it, and do not count it as looking away.
        if faces == 0 or sample is None or sample.metrics is None:
            self._window = []
            self._end_away()
            if self._no_face_since is None:
                self._no_face_since = now
            if not self._no_face_reported and now - self._no_face_since >= self.cfg.no_face_seconds:
                self._no_face_reported = True
                events.append(TrackerEvent("no_face", now - self._no_face_since))
            self._multi_since = None
            self._multi_reported = False
            return events
        self._no_face_since = None
        self._no_face_reported = False

        # More than one face.
        if faces > 1:
            if self._multi_since is None:
                self._multi_since = now
            if not self._multi_reported and now - self._multi_since >= self.cfg.no_face_seconds:
                self._multi_reported = True
                events.append(TrackerEvent("multi_face", now - self._multi_since))
        else:
            self._multi_since = None
            self._multi_reported = False

        # Gaze: average a few samples to remove jitter, then compare with the calibrated baseline.
        self._window.append(sample.metrics)
        if len(self._window) > self.cfg.smoothing:
            self._window.pop(0)
        n = len(self._window)
        iris_values = [m.iris_x for m in self._window if m.iris_x is not None]
        avg = Metrics(yaw=sum(m.yaw for m in self._window) / n, pitch=sum(m.pitch for m in self._window) / n,
                      iris_x=sum(iris_values) / len(iris_values) if iris_values else None)

        if is_looking_away(avg, self.baseline, self.cfg):
            self._last_seen_away = now
            if self._away_since is None:
                self._away_since = now
                self._next_report_at = now + self.cfg.min_away_seconds
                self._reports = 0
            if now >= self._next_report_at:
                # First report once the look-away lasts min_away_seconds, then again every repeat_seconds.
                duration = self.cfg.min_away_seconds if self._reports == 0 else self.cfg.repeat_seconds
                events.append(TrackerEvent("looking_away", duration))
                self._reports += 1
                self._next_report_at += self.cfg.repeat_seconds
        elif (self._away_since is not None and self._last_seen_away is not None
              and now - self._last_seen_away > self.cfg.grace_seconds):
            self._end_away()  # looked back at the screen for longer than the grace period
        return events

    def _end_away(self) -> None:
        self._away_since = None
        self._last_seen_away = None
        self._reports = 0

    def is_away(self) -> bool:
        return self._away_since is not None


__all__ = ["Point", "Metrics", "Sample", "GazeConfig", "DEFAULT_GAZE", "Baseline", "TrackerEvent", "compute_metrics",
           "calibrate", "is_looking_away", "GazeTracker"]
