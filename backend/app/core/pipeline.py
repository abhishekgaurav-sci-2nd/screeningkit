"""The client's hiring process: the rounds a client runs, the result a person marks at each round, and the status that follows.

A client has an ordered list of rounds (by default Screening, R1, R2, R3 and R4). Staff mark a result for a candidate at a round. A round
that was removed from the client's process is kept (inactive) so the candidates who reached it stay counted.

The candidate's status is worked out from the marks, never typed in: it comes from the LAST round (in order) that has a mark.
Rounds before it that have no mark count as skipped, and rounds after it as not reached.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

DEFAULT_ROUNDS = ("Screening", "R1", "R2", "R3", "R4")

# What can be marked at a round.
SCHEDULED, CLEARED, SELECTED, REJECTED, WITHDREW, BACKED_OUT, ANOTHER_SELECTED, SKIPPED = (
    "scheduled", "cleared", "selected", "rejected", "withdrew", "backed_out", "another_selected", "skipped")
RESULTS = (SCHEDULED, CLEARED, SELECTED, REJECTED, WITHDREW, BACKED_OUT, ANOTHER_SELECTED, SKIPPED)

# The client's status for a candidate.
S_SELECTED, S_REJECTED, S_WITHDRAWN, S_BACKED_OUT, S_ANOTHER, S_OTHER = (
    "selected", "rejected", "withdrawn", "backed_out", "another_selected", "other")
STATUS_ORDER = (S_SELECTED, S_REJECTED, S_WITHDRAWN, S_BACKED_OUT, S_ANOTHER, S_OTHER)
STATUS_LABEL = {S_SELECTED: "Selected", S_REJECTED: "Rejected", S_WITHDRAWN: "Withdrawn", S_BACKED_OUT: "Backed out",
                S_ANOTHER: "Another candidate selected", S_OTHER: "Other"}
_FROM_RESULT = {SELECTED: S_SELECTED, REJECTED: S_REJECTED, WITHDREW: S_WITHDRAWN, BACKED_OUT: S_BACKED_OUT, ANOTHER_SELECTED: S_ANOTHER}


def client_status(marks: Sequence[Tuple[str, str]]) -> Tuple[str, Optional[str]]:
    """(status, round id the status happened at) from `marks`: (round id, result) pairs in round order, marked rounds only.

    Selected, rejected, withdrew, backed out and another candidate selected decide the status. Scheduled and cleared mean the
    candidate is still in the process, which is "other". A skipped mark does not count. No marks at all is "other" with no round."""
    for round_id, result in reversed(list(marks)):
        if result == SKIPPED:
            continue
        return _FROM_RESULT.get(result, S_OTHER), round_id
    return S_OTHER, None


def journey(round_ids: Sequence[str], marks: Dict[str, str]) -> Dict[str, str]:
    """What each round shows for one candidate: the mark, or "skipped" before the last marked round, or "" (not reached) after it.
    `round_ids` is every round in order (active or not); `marks` is round id to result."""
    last = max((i for i, r in enumerate(round_ids) if r in marks), default=-1)
    return {r: marks.get(r, SKIPPED if i < last else "") for i, r in enumerate(round_ids)}


def tiles(rows: Sequence[Tuple[str, Optional[str]]], round_ids: Sequence[str]) -> List[Dict[str, object]]:
    """The status tiles: for each status, how many candidates, and for each round how many had that status at that round.
    `rows` holds one (status, round id) per candidate."""
    total = len(rows)
    out: List[Dict[str, object]] = []
    for status in STATUS_ORDER:
        mine = [(s, r) for s, r in rows if s == status]
        out.append({"status": status, "label": STATUS_LABEL[status], "count": len(mine),
                    "percent": round(100.0 * len(mine) / total, 1) if total else 0.0,
                    "rounds": {r: sum(1 for _, rr in mine if rr == r) for r in round_ids} if status != S_OTHER else {}})
    return out
