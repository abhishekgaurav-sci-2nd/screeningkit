"""Face match with ID: compare a selfie with an ID photo. SWITCHED OFF: needs consent and Legal approval.

One model: SFace with YuNet (OpenCV, free, commercial use allowed), run on our own server. No account, no per-use fee.
Paid or licence-restricted face models (AWS Rekognition, InsightFace) are deliberately not part of this project.
"""
from __future__ import annotations

from typing import Any, Optional

MODELS = ("sface",)


def get_face_matcher(settings: Optional[Any] = None, model: Optional[str] = None):
    """The face matcher. Raises ValueError for any model other than sface. Note: this does not switch face matching on in the app."""
    from ..shared.config import AISettings
    s = settings or AISettings.from_env()
    name = (model or s.face_match_model).lower()
    if name == "sface":
        from .matcher import FaceMatcher
        return FaceMatcher(s)
    raise ValueError("FACE_MATCH_MODEL must be sface (the only face model in this project)")


MAX_IMAGE_BYTES = 5 * 1024 * 1024


MAX_IMAGE_SIDE = 4096  # pixels; a 12-megapixel phone photo is about 4000 x 3000
MAX_IMAGE_PIXELS = 16_000_000  # ~48 MB once decoded


def image_size(data: bytes):
    """(width, height) of a PNG or JPEG read from its header, without decoding it; None for anything else. The compressed size
    is limited elsewhere, but a tiny file can decode to gigabytes, so the size in pixels is checked before decoding."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] == b"\xff\xd8":
        i, n = 2, len(data)
        while i + 9 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:  # markers without a length
                i += 2
                continue
            if marker == 0xFF:
                i += 1
                continue
            length = int.from_bytes(data[i + 2:i + 4], "big")
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):  # a start-of-frame marker holds the size
                return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
            i += 2 + max(2, length)
    return None


def decode_image(data: bytes):
    """JPEG or PNG bytes to an OpenCV (BGR) image, or None when they are not a readable picture or are too large in pixels."""
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    size = image_size(data)
    if size is None or min(size) < 1 or max(size) > MAX_IMAGE_SIDE or size[0] * size[1] > MAX_IMAGE_PIXELS:
        return None
    import cv2
    import numpy as np
    return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)


def match_bytes(matcher: Any, selfie: bytes, reference: bytes):
    """Compare two pictures given as JPEG/PNG bytes (a camera frame and the reference photo or an ID photo).
    The pictures are decoded in memory and never written anywhere."""
    from .matcher import MatchResult
    a, b = decode_image(selfie), decode_image(reference)
    if a is None or b is None:
        return MatchResult(None, None, "could not read the %s" % ("camera picture" if a is None else "reference picture"))
    return matcher.match(a, b)
