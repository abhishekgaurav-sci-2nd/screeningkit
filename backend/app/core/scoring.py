"""Scorecard: 100 points over six dimensions with a result band (features F45, F47).

Each question is rated against an anchored rubric (rating out of `max_rating`) and maps to
one dimension. Dimension scores are scaled to an equal share of 100 points. If some
dimensions were not covered by any question, the total is normalised over the covered
ones and `coverage` reports how many were covered. The six dimension names, the rating
scale and the band thresholds are open questions (docs Section 15.4).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, Sequence, Tuple

from .settings import Settings


@dataclass(frozen=True)
class QuestionScore:
    question_id: str
    dimension: str
    rating: float
    max_rating: float = 4.0
    weight: float = 1.0
    needs_review: bool = False  # e.g. evidence quotes could not be verified


@dataclass
class Scorecard:
    total: float
    band: str
    dimension_scores: Dict[str, float] = field(default_factory=dict)
    dimension_max: float = 0.0
    coverage: float = 0.0
    needs_review: bool = False


def band_for(total: float, bands: Sequence[Tuple[int, str]]) -> str:
    for threshold, name in bands:
        if total >= threshold:
            return name
    return bands[-1][1]


def build_scorecard(scores: Iterable[QuestionScore], settings: Settings) -> Scorecard:
    scores = list(scores)
    dims = settings.dimensions
    per_dim_max = 100.0 / len(dims)
    grouped: Dict[str, list] = {d: [] for d in dims}
    for s in scores:
        if s.dimension not in grouped:
            raise ValueError("unknown dimension: %s" % s.dimension)
        if not (0 <= s.rating <= s.max_rating) or s.max_rating <= 0 or s.weight <= 0:
            raise ValueError("invalid rating for question %s" % s.question_id)
        grouped[s.dimension].append(s)

    dim_scores: Dict[str, float] = {}
    for dim, items in grouped.items():
        if not items:
            continue
        weight_sum = sum(i.weight for i in items)
        pct = sum(i.weight * i.rating / i.max_rating for i in items) / weight_sum
        dim_scores[dim] = round(pct * per_dim_max, 2)

    covered = len(dim_scores)
    total = round(sum(dim_scores.values()) / (per_dim_max * covered) * 100, 1) if covered else 0.0
    return Scorecard(
        total=total,
        band=band_for(total, settings.bands),
        dimension_scores=dim_scores,
        dimension_max=round(per_dim_max, 2),
        coverage=round(covered / len(dims), 2),
        needs_review=any(s.needs_review for s in scores),
    )
