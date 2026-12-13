"""Where a candidate is in the process. One definition, used by the database layer and the dashboards."""
from __future__ import annotations

from typing import Any, Dict, Optional

from .interview import Phase

STATUS_ORDER = ["invited", "opened", "mcq", "interview", "coding", "completed", "incomplete", "ended", "no_show"]
# opened: the link was opened but no round has started. incomplete: opened or started, then left without finishing (see effective_status).
# no_show: invited, but nobody opened the link before it stopped working (worked out from the invitation, not the session).

TEST_OVER_AFTER_SECONDS = 90 * 60  # the test is about 60 minutes: 90 minutes after it really started, a candidate who has not finished has left
OPENED_GRACE_SECONDS = 30 * 60  # a link opened but never started is "incomplete" this long after the link stopped working


def effective_status(status: str, test_started_at: Optional[float], extra_time_pct: int, link_closes_at: Optional[float], now: float) -> str:
    """The status to show for a session right now. `session_status` says how far the candidate got; this adds the time rule, which the
    kept summaries cannot hold because it changes while nobody saves the session."""
    if status in ("mcq", "interview", "coding") and test_started_at:
        if now > test_started_at + TEST_OVER_AFTER_SECONDS * (1 + max(0, extra_time_pct) / 100):
            return "incomplete"
    elif status == "opened" and link_closes_at and now > link_closes_at + OPENED_GRACE_SECONDS:
        return "incomplete"
    return status


def session_status(s: Dict[str, Any]) -> str:
    coding = s.get("coding")
    mcq = s.get("mcq")
    if s["monitor"].ended:
        return "ended"
    if coding is not None and coding.done:
        return "completed"
    if coding is not None or s["interview"].phase is Phase.DONE:
        return "coding"
    if s["interview"].phase is Phase.NOT_STARTED:
        if mcq is not None and mcq.started_at is not None and not mcq.done:
            return "mcq"  # answering the multiple-choice questions
        if mcq is not None and mcq.done:
            return "interview"  # between rounds, about to start the scenario questions
        return "opened"
    return "interview"
