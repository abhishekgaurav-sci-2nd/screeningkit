"""Same-person check during a screening (ai/face_match). OFF unless FACE_MATCH_ENABLED=true.

Face matching is biometric processing: switch it on only with the candidate's explicit consent and Legal approval.
How it works when on:
  - at the setup check the candidate agrees and a reference photo is taken;
  - while they answer, the browser sends a camera frame now and then and it is compared with the reference;
  - a different person is logged for the reviewer (`different_person`); it never ends or blocks the screening;
  - an optional ID photo is compared with the reference once (`id_photo_mismatch` when it does not match).
Pictures are compared in memory and never stored: the reference photo lives in this process's memory only, for the
session, and only the scores are kept with the session.
"""
from __future__ import annotations

import base64
import logging
import threading
from typing import Tuple, Any, Dict, Optional

log = logging.getLogger("screenkit")

MAX_PICTURE_BYTES = 5 * 1024 * 1024
FACE_CHECK_TIMEOUT_SECONDS = 15.0
DEFAULT_CHECK_SECONDS = 30


def check_seconds() -> int:
    """How often the browser sends a camera frame (FACE_CHECK_SECONDS, default 30, kept between 5 and 600)."""
    import os
    try:
        value = int(os.environ.get("FACE_CHECK_SECONDS", DEFAULT_CHECK_SECONDS))
    except ValueError:
        value = DEFAULT_CHECK_SECONDS
    return max(5, min(600, value))


class LocalFaceMatch:
    """Runs the matcher in this process (in-process mode)."""

    def __init__(self, matcher: Any) -> None:
        self._matcher = matcher
        self.name = matcher.name

    def match(self, image: bytes, reference: bytes) -> Dict[str, Any]:
        from ai.face_match import match_bytes
        r = match_bytes(self._matcher, image, reference)
        return {"same_person": r.same_person, "score": r.score, "reason": r.reason, "model": self.name}


class RemoteFaceMatch:
    """Asks the AI service (service mode)."""

    def __init__(self, client: Any, name: str = "ai-service") -> None:
        self._client = client
        self.name = name

    def match(self, image: bytes, reference: bytes) -> Dict[str, Any]:
        body = {"image_b64": base64.b64encode(image).decode(), "reference_b64": base64.b64encode(reference).decode()}
        # A camera check comes every 30 s and the next one will do: no retries and a short wait, so a slow service cannot hold a worker thread.
        return self._client.request("POST", "/v1/face/match", body, timeout=FACE_CHECK_TIMEOUT_SECONDS, attempts=1).json()


def build_face_match(cfg: Any, demo: bool, client: Any = None) -> Any:
    """The face matcher, or None: off by default, never in the demo sandbox."""
    if demo:
        return None
    try:
        from ai.shared.config import AISettings
        settings = AISettings.from_env()
    except Exception:
        return None
    if not settings.face_match_enabled:
        return None
    if client is not None:
        return RemoteFaceMatch(client, settings.face_match_model)
    try:
        from ai.face_match import get_face_matcher
        return LocalFaceMatch(get_face_matcher(settings))
    except Exception as exc:  # not installed or unknown model
        log.warning("FACE_MATCH_ENABLED=true but face match cannot start here (%s); it stays off", exc)
        return None


class ReferencePhotos:
    """Reference photos by session id, in memory only (never written to disk or the database).
    An entry expires after a few hours and the map holds a bounded number, so abandoned sessions cannot make it grow."""

    TTL_SECONDS = 6 * 3600
    MAX_ENTRIES = 2000

    def __init__(self, clock: Any = None) -> None:
        import time
        self._clock = clock or time.time
        self._photos: Dict[str, Tuple[float, bytes]] = {}
        self._lock = threading.Lock()

    def _purge(self) -> None:
        now = self._clock()
        for key in [k for k, (t, _) in self._photos.items() if now - t > self.TTL_SECONDS]:
            del self._photos[key]
        while len(self._photos) > self.MAX_ENTRIES:
            del self._photos[next(iter(self._photos))]  # the oldest first

    def set(self, session_id: str, data: bytes) -> None:
        with self._lock:
            self._photos.pop(session_id, None)
            self._photos[session_id] = (self._clock(), data)
            self._purge()

    def get(self, session_id: str) -> Optional[bytes]:
        with self._lock:
            self._purge()
            entry = self._photos.get(session_id)
            return entry[1] if entry else None

    def has(self, session_id: str) -> bool:
        return self.get(session_id) is not None

    def drop(self, session_id: str) -> None:
        with self._lock:
            self._photos.pop(session_id, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._photos)


def new_identity() -> Dict[str, Any]:
    """What is kept with the session: scores and counts only, no pictures."""
    return {"model": None, "reference_at": None, "checks": 0, "no_face": 0, "mismatches": 0,
            "last_score": None, "lowest_score": None, "id_photo": None}


def record_check(identity: Dict[str, Any], result: Dict[str, Any]) -> None:
    identity["checks"] += 1
    score = result.get("score")
    if score is None:
        identity["no_face"] += 1
        return
    identity["last_score"] = score
    low = identity.get("lowest_score")
    identity["lowest_score"] = score if low is None else min(low, score)
    if result.get("same_person") is False:
        identity["mismatches"] += 1
