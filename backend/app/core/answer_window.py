"""Server-authoritative timed answer window (features F24, F25, F41).

Rules from the feature list:
- each question has its own timed window and there is NO grace period
- a warning fires at 15 seconds remaining
- audio is accepted only while the window is open (the mic is open only in the window)
- a camera or connection loss pauses the timer for up to a maximum total (default 2 min)

The class takes the current time as an argument so it is deterministic and testable.
The server calls tick() and decides when a window closes; the client only displays it.
"""
from __future__ import annotations

from enum import Enum
from typing import List, Optional


class WindowState(str, Enum):
    PENDING = "pending"
    OPEN = "open"
    PAUSED = "paused"
    CLOSED = "closed"


class CloseReason(str, Enum):
    TIMEOUT = "timeout"
    FINISHED_EARLY = "finished_early"
    PAUSE_EXPIRED = "pause_expired"


class AnswerWindow:
    def __init__(
        self,
        duration_seconds: float,
        warning_seconds: float = 15,
        pause_max_seconds: float = 120,
        extra_time_pct: float = 0,
    ) -> None:
        if duration_seconds <= 0:
            raise ValueError("duration_seconds must be positive")
        if extra_time_pct < 0:
            raise ValueError("extra_time_pct cannot be negative")
        self.duration = duration_seconds * (1 + extra_time_pct / 100.0)  # accommodations
        self.warning_seconds = warning_seconds
        self.pause_max_seconds = pause_max_seconds
        self.state = WindowState.PENDING
        self.close_reason: Optional[CloseReason] = None
        self._deadline: Optional[float] = None
        self._warned = False
        self._paused_at: Optional[float] = None
        self._remaining_at_pause: Optional[float] = None
        self._pause_used = 0.0
        self.closed_at: Optional[float] = None

    # --- lifecycle -----------------------------------------------------------------
    def open(self, now: float) -> float:
        if self.state is not WindowState.PENDING:
            raise ValueError("window already opened")
        self.state = WindowState.OPEN
        self._deadline = now + self.duration
        return self._deadline

    def finish_early(self, now: float) -> None:
        self.tick(now)
        if self.state is WindowState.OPEN:
            self._close(CloseReason.FINISHED_EARLY, now)

    def pause(self, now: float) -> bool:
        """Pause on camera or connection loss. Returns False if no pause budget is left."""
        self.tick(now)
        if self.state is not WindowState.OPEN or self._pause_used >= self.pause_max_seconds:
            return False
        self.state = WindowState.PAUSED
        self._paused_at = now
        self._remaining_at_pause = self._deadline - now  # type: ignore[operator]
        return True

    def resume(self, now: float) -> bool:
        """Resume at the same point. Returns False if the pause budget ran out."""
        self.tick(now)
        if self.state is not WindowState.PAUSED:
            return False
        elapsed = now - self._paused_at  # type: ignore[operator]
        self._pause_used += elapsed
        self.state = WindowState.OPEN
        self._deadline = now + self._remaining_at_pause  # type: ignore[operator]
        self._paused_at = None
        return True

    def tick(self, now: float) -> List[str]:
        """Advance the state machine. Returns events that happened: 'warning', 'closed'."""
        events: List[str] = []
        if self.state is WindowState.OPEN:
            remaining = self._deadline - now  # type: ignore[operator]
            if remaining <= 0:
                self._close(CloseReason.TIMEOUT, self._deadline)  # type: ignore[arg-type]
                events.append("closed")
            elif remaining <= self.warning_seconds and not self._warned:
                self._warned = True
                events.append("warning")
        elif self.state is WindowState.PAUSED:
            budget_left = self.pause_max_seconds - self._pause_used
            if now - self._paused_at >= budget_left:  # type: ignore[operator]
                self._close(CloseReason.PAUSE_EXPIRED, now)
                events.append("closed")
        return events

    # --- queries -------------------------------------------------------------------
    def remaining(self, now: float) -> float:
        if self.state is WindowState.PENDING:
            return self.duration
        if self.state is WindowState.PAUSED:
            return self._remaining_at_pause  # type: ignore[return-value]
        if self.state is WindowState.CLOSED:
            return 0.0
        return max(0.0, self._deadline - now)  # type: ignore[operator]

    def accepts_audio(self, now: float) -> bool:
        """True only while the window is open. There is no grace period."""
        return self.state is WindowState.OPEN and now < self._deadline  # type: ignore[operator]

    def _close(self, reason: CloseReason, at: float) -> None:
        self.state = WindowState.CLOSED
        self.close_reason = reason
        self.closed_at = at
