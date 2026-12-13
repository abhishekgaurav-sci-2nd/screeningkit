"""Integrity policy: warn with a visible count, end the session at the limit, allow a human
to reinstate (features F36, F38, F40, F42, F43).

The limits are Admin settings. Whether a session may end automatically, and whether a
recruiter can reinstate, are open questions (docs Section 15.4), so both are configurable.
Looking away is only counted when it lasts at least `looking_away_min_seconds`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .settings import Settings

LOOKING_AWAY = "looking_away"
TAB_SWITCH = "tab_switch"
TAB_AWAY = "tab_away"  # how long the candidate stayed away from the test window; at tab_away_seconds the session ends
COUNTED = (LOOKING_AWAY, TAB_SWITCH)
LOGGED_ONLY = ("paste", "keystroke_anomaly", "no_face", "multi_face", "camera_lost", "connection_lost",
               "phone_detected", "book_detected", "laptop_detected", "second_screen_detected",  # seen on camera (MediaPipe)
               "second_voice",  # another voice in a saved answer (pyannote)
               "different_person", "id_photo_mismatch",  # same-person check (ai/face_match, only when switched on)
               "page_reloaded")  # the candidate refreshed or reopened the page while the test was running (it carries on from where they were)


@dataclass(frozen=True)
class Outcome:
    type: str
    counted: bool
    count: int
    limit: int
    ended: bool
    message: str


@dataclass
class IntegrityEvent:
    type: str
    t: float
    duration: float
    counted: bool


class IntegrityMonitor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.events: List[IntegrityEvent] = []
        self.counts: Dict[str, int] = {LOOKING_AWAY: 0, TAB_SWITCH: 0}
        self.ended = False
        self.ended_by: Optional[str] = None
        self.reinstatements: List[dict] = []

    def _limit(self, event_type: str) -> int:
        return self.settings.looking_away_limit if event_type == LOOKING_AWAY else self.settings.tab_switch_limit

    def record(self, event_type: str, t: float, duration: float = 0.0) -> Outcome:
        if event_type not in COUNTED and event_type not in LOGGED_ONLY and event_type != TAB_AWAY:
            raise ValueError("unknown integrity event type: %s" % event_type)

        if event_type == TAB_AWAY:
            limit = self.settings.tab_away_seconds
            if self.ended or duration < limit:
                self.events.append(IntegrityEvent(event_type, t, duration, False))  # the time away is kept for the reviewer
                return Outcome(event_type, False, 0, 0, self.ended, "Logged.")
            self.ended = True
            self.ended_by = TAB_AWAY
            self.events.append(IntegrityEvent(event_type, t, duration, True))
            return Outcome(event_type, True, 1, 1, True,
                           "Session ended: you were away from the test window for more than %d seconds. A reviewer will look at this." % limit)

        if event_type in LOGGED_ONLY:
            self.events.append(IntegrityEvent(event_type, t, duration, False))
            return Outcome(event_type, False, 0, 0, self.ended, "Logged.")

        short_glance = event_type == LOOKING_AWAY and duration < self.settings.looking_away_min_seconds
        if self.ended or short_glance:
            self.events.append(IntegrityEvent(event_type, t, duration, False))
            return Outcome(event_type, False, self.counts[event_type], self._limit(event_type), self.ended,
                           "Session already ended." if self.ended else "Short glance, not counted.")

        self.counts[event_type] += 1
        self.events.append(IntegrityEvent(event_type, t, duration, True))
        count, limit = self.counts[event_type], self._limit(event_type)
        what = "looking away from the screen" if event_type == LOOKING_AWAY else "leaving the test window"
        if count >= limit:
            self.ended = True
            self.ended_by = event_type
            return Outcome(event_type, True, count, limit, True,
                           "Session ended: the limit for %s was reached. A reviewer will look at this." % what)
        return Outcome(event_type, True, count, limit, False,
                       "Warning: %s was detected." % what)  # no counts and no "session continues": the candidate is not told the limit

    def clip_range(self, event_t: float) -> Tuple[float, float]:
        """Clip window around a flag: 10 seconds either side (F42)."""
        pad = self.settings.clip_padding_seconds
        return (max(0.0, event_t - pad), event_t + pad)

    def reinstate(self, reviewer: str, note: str, t: float, reset_counts: bool = True) -> dict:
        """Human reinstatement with a mandatory note (F43). Returns an audit record."""
        if not self.settings.reinstate_allowed:
            raise PermissionError("reinstatement is disabled in settings")
        if not self.ended:
            raise ValueError("session has not ended")
        if not reviewer.strip() or not note.strip():
            raise ValueError("reviewer and note are required")
        record = {"reviewer": reviewer.strip(), "note": note.strip(), "t": t, "reason_ended": self.ended_by}
        if reset_counts and self.ended_by in self.counts:
            self.counts[self.ended_by] = 0  # assumption: fresh chance after a human decision
        self.ended = False
        self.ended_by = None
        self.reinstatements.append(record)
        return record
