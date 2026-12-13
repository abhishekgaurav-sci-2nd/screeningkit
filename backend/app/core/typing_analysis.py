"""Paste and keystroke analysis for the coding step (feature F33).

Paste and unusual typing are LOGGED. (The page refuses text pasted from outside it, but the attempt is still logged.) Reviewers see the flags next to the
code. The browser sends compact input events; this module turns them into flags.
Thresholds are placeholders to tune on pilot data.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence

LARGE_INSERT_CHARS = 80  # one input event adding this many characters, not from paste
FAST_TYPING_CHARS_PER_SECOND = 14.0  # sustained, well above fast human typing (about 8)
FAST_TYPING_MIN_CHARS = 60


@dataclass(frozen=True)
class InputEvent:
    t: float  # seconds since the coding step started
    kind: str  # "type", "paste", "delete" or "other"
    chars: int  # characters inserted (0 for delete)


def analyze(events: Sequence[InputEvent]) -> Dict[str, object]:
    pastes = [e for e in events if e.kind == "paste"]
    flags: List[dict] = []
    for e in pastes:
        flags.append({"type": "paste", "t": e.t, "chars": e.chars})
    for e in events:
        if e.kind in ("type", "other") and e.chars >= LARGE_INSERT_CHARS:
            flags.append({"type": "large_insert", "t": e.t, "chars": e.chars})

    typed = sorted((e for e in events if e.kind == "type" and e.chars > 0), key=lambda e: e.t)
    if len(typed) >= 2:
        # Sliding window over typed events: sustained speed in characters per second.
        start = 0
        total = 0
        for end, ev in enumerate(typed):
            total += ev.chars
            while typed[end].t - typed[start].t > 10.0:
                total -= typed[start].chars
                start += 1
            span = typed[end].t - typed[start].t
            if total >= FAST_TYPING_MIN_CHARS and span > 0 and total / span > FAST_TYPING_CHARS_PER_SECOND:
                flags.append({"type": "fast_typing", "t": ev.t, "chars_per_second": round(total / span, 1)})
                break

    return {
        "paste_count": len(pastes),
        "pasted_chars": sum(e.chars for e in pastes),
        "typed_chars": sum(e.chars for e in events if e.kind == "type"),
        "flags": flags,
    }
