"""Builds the scorecard for a session (features F45 to F48, F50).

Per spoken question: the answer (main question plus its follow-up) is scored against the question's rubric,
evidence quotes are verified against the transcript, and the rating maps to one dimension. The coding step
adds one rating from the hidden tests. A person can override any rating, and every override is recorded.
Every rating is out of 10 (stored with each item as max_rating, so scorecards saved on the older 0 to 4 scale still read correctly). Dimension names and the mapping below are placeholders until the SMEs confirm them.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Sequence

from .coding import CodingRound
from ai.answer_scoring.evidence import verify_evidence
from .interview import Interview
from .mcq import McqRound
from .questions import Question
from ai.answer_scoring.scorer import MAX_RATING, Scorer
from .scoring import QuestionScore, build_scorecard
from .settings import BAND_NOTES, Settings

# PLACEHOLDER mapping from seed questions to dimensions.
DIMENSION_BY_QUESTION = {
    "py-1": "Debugging", "py-2": "Technical depth", "sql-1": "Problem solving", "js-1": "Technical depth",
    "js-2": "Technical depth", "api-1": "System design", "test-1": "Code quality", "ops-1": "Debugging",
    "gen-1": "Problem solving", "gen-2": "System design", "gen-3": "Communication", "gen-4": "Communication",
}
CODING_DIMENSION = "Code quality"
MCQ_DIMENSION = "Technical depth"
CODING_WEIGHT = 2.0
DECISIONS = ("advance", "hold", "decline")


def _question(interview: Interview, question_id: str) -> Optional[Question]:
    """The question as the candidate saw it (frozen in the session), so later bank edits never change a stored score."""
    return next((q for q in interview._questions if q.id == question_id), None)


def _coding_item(task: Any, sub: Any) -> Dict[str, Any]:
    ratio = sub.hidden_passed / sub.hidden_total if sub.hidden_total else 0.0
    return {
        "kind": "coding", "question_id": "coding:" + task.id, "text": "Coding: " + task.title,
        "skill": "coding", "dimension": CODING_DIMENSION, "rubric": [], "answer": "",
        "model_rating": round(MAX_RATING * ratio, 2), "max_rating": MAX_RATING,
        "rationale": "Passed %d of %d hidden tests and %d of %d example tests."
                     % (sub.hidden_passed, sub.hidden_total, sub.visible_passed, sub.visible_total),
        "evidence": [], "rejected_evidence": 0, "needs_review": False, "unscored": False, "weight": CODING_WEIGHT,
    }


def score_session(interview: Interview, coding: Any, scorer: Scorer, settings: Settings, mcq: Optional[McqRound] = None) -> Dict[str, Any]:
    """Run the scorer on every answered question. Returns the base scorecard items (before overrides)."""
    items: List[Dict[str, Any]] = []
    seen = []
    for turn in interview.turns:
        if turn.question_id in seen:
            continue
        seen.append(turn.question_id)
        question = _question(interview, turn.question_id)
        if question is None:
            continue
        parts = [t.transcript for t in interview.turns if t.question_id == question.id and t.transcript]
        if not any(t.transcript is not None for t in interview.turns if t.question_id == question.id):
            continue  # asked but not answered (session ended): not part of the score
        answer = "\n\n".join(parts)
        scored = scorer.score(question, answer)
        check = verify_evidence(answer, scored.evidence)
        unscored = scored.rating is None
        needs_review = (scored.needs_review or bool(check.rejected)
                        or (scored.rating is not None and scored.rating >= 2 and not check.verified))
        items.append({
            "kind": "interview", "question_id": question.id, "text": question.text, "skill": question.skill,
            "dimension": DIMENSION_BY_QUESTION.get(question.id, "Problem solving"),
            "rubric": list(question.rubric), "answer": answer, "model_rating": scored.rating,
            "rationale": scored.rationale, "evidence": check.verified, "rejected_evidence": len(check.rejected),
            "needs_review": needs_review, "unscored": unscored, "weight": 1.0, "max_rating": MAX_RATING,
        })
    if mcq is not None:
        for q in mcq.questions:  # typed theory answers are rated against the rubric like spoken answers
            answer = mcq.texts.get(q.id)
            if q.type != "theory" or not answer:
                continue
            scored = scorer.score(q, answer)
            check = verify_evidence(answer, scored.evidence)
            needs_review = (scored.needs_review or bool(check.rejected)
                            or (scored.rating is not None and scored.rating >= 2 and not check.verified))
            items.append({
                "kind": "theory", "question_id": q.id, "text": q.text, "skill": q.skill, "dimension": "Technical depth",
                "rubric": list(q.rubric), "answer": answer, "model_rating": scored.rating, "rationale": scored.rationale,
                "evidence": check.verified, "rejected_evidence": len(check.rejected), "needs_review": needs_review,
                "unscored": scored.rating is None, "weight": 1.0, "max_rating": MAX_RATING,
            })
    if mcq is not None and mcq.result is not None:
        for skill, e in sorted(mcq.result.by_skill.items()):
            ratio = e["correct"] / e["total"] if e["total"] else 0.0
            items.append({
                "kind": "mcq", "question_id": "mcq:" + skill, "text": "Multiple choice: %s (%d of %d correct)" % (skill, e["correct"], e["total"]),
                "skill": skill, "dimension": MCQ_DIMENSION, "rubric": [], "answer": "", "model_rating": round(MAX_RATING * ratio, 2), "max_rating": MAX_RATING,
                "rationale": "Answered %d of %d multiple-choice questions on %s correctly." % (e["correct"], e["total"], skill),
                "evidence": [], "rejected_evidence": 0, "needs_review": False, "unscored": False, "weight": 1.0,
            })
    if isinstance(coding, CodingRound):
        for tid in coding.final:  # only the questions the candidate marked as final (or that filled the gap at time-up)
            w = coding.work[tid]
            if w.submission is not None:
                items.append(_coding_item(w.task, w.submission))
    return {"scorer": {"name": scorer.name, "version": scorer.version, "is_placeholder": scorer.is_placeholder},
            "items": items, "scored_at": time.time()}


def assemble(base: Dict[str, Any], overrides: Dict[str, Dict[str, Any]], settings: Settings,
             total_questions: int) -> Dict[str, Any]:
    """Apply human overrides, then compute dimension scores, total and result band."""
    items: List[Dict[str, Any]] = []
    scores: List[QuestionScore] = []
    for raw in base["items"]:
        item = dict(raw)
        override = overrides.get(item["question_id"])
        item["override"] = override
        item["rating"] = override["rating"] if override else item["model_rating"]
        items.append(item)
        if item["rating"] is not None:  # an unscored answer stays out of the total until a person rates it
            scores.append(QuestionScore(item["question_id"], item["dimension"], float(item["rating"]), float(item.get("max_rating", 4)),
                                        item["weight"], item["needs_review"] and not override))
    card = build_scorecard(scores, settings)
    return {
        "scorer": base["scorer"], "scored_at": base["scored_at"], "items": items,
        "total": card.total, "band": card.band, "band_note": BAND_NOTES.get(card.band, ""), "dimension_scores": card.dimension_scores,
        "dimension_max": card.dimension_max, "coverage": card.coverage,
        "dimensions": list(settings.dimensions),
        "needs_review": card.needs_review or any(i["unscored"] and not i["override"] for i in items),
        "interview_answered": sum(1 for i in items if i["kind"] == "interview"), "interview_total": total_questions,
    }


def validate_override(rating: Any, reviewer: str, note: str, max_rating: int = MAX_RATING) -> int:
    if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= max_rating:
        raise ValueError("rating must be a whole number from 0 to %d" % max_rating)
    if not reviewer.strip() or not note.strip():
        raise ValueError("reviewer and note are required")
    return rating
