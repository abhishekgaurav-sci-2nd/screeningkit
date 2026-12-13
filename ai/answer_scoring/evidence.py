"""Verify that AI-provided evidence quotes really appear in the candidate's transcript.

The scorecard shows the candidate's own words as evidence (F46, F48). An LLM can invent
or paraphrase a quote, so every quote is checked in code before it is shown. A quote that
cannot be found is rejected and the rating is flagged for human review.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


def _normalize_with_map(text: str) -> Tuple[str, List[int]]:
    """Lowercase, drop punctuation, collapse whitespace. Keep a map to original positions."""
    text = text.replace("’", "'").replace("‘", "'")
    out: List[str] = []
    idx: List[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        folded = ch.casefold()
        if folded.isalnum() or folded == "'":
            for c in folded:
                out.append(c)
                idx.append(i)
            prev_space = False
        elif not prev_space:
            out.append(" ")
            idx.append(i)
            prev_space = True
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def find_span(transcript: str, quote: str) -> Optional[Tuple[int, int]]:
    """Return (start, end) of the quote in the original transcript, or None."""
    norm_t, idx = _normalize_with_map(transcript)
    norm_q, _ = _normalize_with_map(quote)
    if not norm_q:
        return None
    pos = norm_t.find(norm_q)
    if pos < 0:
        return None
    return idx[pos], idx[pos + len(norm_q) - 1] + 1


@dataclass
class EvidenceResult:
    verified: List[dict] = field(default_factory=list)
    rejected: List[dict] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return bool(self.rejected) or not self.verified


def verify_evidence(transcript: str, quotes: List[str], min_words: int = 3) -> EvidenceResult:
    result = EvidenceResult()
    for quote in quotes:
        words = len(quote.split())
        if words < min_words:
            result.rejected.append({"quote": quote, "reason": "too_short"})
            continue
        span = find_span(transcript, quote)
        if span is None:
            result.rejected.append({"quote": quote, "reason": "not_in_transcript"})
        else:
            result.verified.append({"quote": transcript[span[0]:span[1]], "start": span[0], "end": span[1]})
    return result
