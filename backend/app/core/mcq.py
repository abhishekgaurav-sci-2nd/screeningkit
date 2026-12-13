"""Knowledge round of the 60-minute plan: multiple-choice questions and short typed theory answers.

One shared clock for the whole round. The candidate can move between questions and change an answer until they submit
or time ends. The server keeps the answers and never sends correct answers to the browser.
  * Multiple choice: options are shuffled per candidate (the same way every time for one session), answers are exchanged
    as positions in the shuffled list, and the server grades them on submit.
  * Theory: the candidate types a few sentences. They are not graded here: the scorer rates them against the question's
    rubric when the scorecard is built, and a person can override the rating.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from .answer_window import AnswerWindow, WindowState
from .questions import Question

FINALIZE_SECONDS = 10.0  # allowance after time ends for the browser to send a final submit; then the server grades what it has


def _rng(session_id: str, question_id: str) -> random.Random:
    return random.Random(hashlib.sha256((session_id + ":" + question_id).encode()).hexdigest())


@dataclass
class McqResult:
    correct: int
    total: int
    by_question: Dict[str, bool]
    by_skill: Dict[str, Dict[str, int]]  # skill -> {"correct": n, "total": n}  (multiple choice only)
    auto_submitted: bool = False
    theory_total: int = 0
    theory_answered: int = 0


class McqRound:
    def __init__(self, questions: Sequence[Question], session_id: str, seconds: int, warning_seconds: int,
                 extra_time_pct: float = 0) -> None:
        mcqs = [q for q in questions if q.type in ("mcq", "theory")]
        if not mcqs:
            raise ValueError("the knowledge round needs at least one question")
        order = list(mcqs)
        _rng(session_id, "order").shuffle(order)  # question order differs between candidates
        self.questions: List[Question] = order
        self.option_order: Dict[str, List[int]] = {}
        for q in order:
            if q.type != "mcq":
                continue
            idx = list(range(len(q.options)))
            _rng(session_id, q.id).shuffle(idx)
            self.option_order[q.id] = idx  # shown position -> original option index
        self.window = AnswerWindow(seconds, warning_seconds, 0, extra_time_pct)
        self.started_at: Optional[float] = None
        self.answers: Dict[str, List[int]] = {}  # question id -> chosen ORIGINAL option indexes (multiple choice)
        self.texts: Dict[str, str] = {}  # question id -> typed answer (theory)
        self.result: Optional[McqResult] = None

    # ---- clock ----------------------------------------------------------------------------
    def start(self, now: float) -> None:
        if self.started_at is None:
            self.started_at = now
            self.window.open(now)

    def tick(self, now: float) -> List[str]:
        events = self.window.tick(now)
        closed_at = self.window.closed_at
        if self.window.state is WindowState.CLOSED and self.result is None and closed_at is not None and now - closed_at > FINALIZE_SECONDS:
            self._grade(auto=True)
        return events

    @property
    def done(self) -> bool:
        return self.result is not None

    def _open(self, now: float) -> None:
        self.tick(now)
        if self.started_at is None:
            raise ValueError("the multiple-choice round has not started")
        if self.done:
            raise ValueError("the multiple-choice round is already submitted")
        if self.window.state is WindowState.CLOSED:
            raise ValueError("time is up for the multiple-choice round")

    @property
    def mcq_total(self) -> int:
        return sum(1 for q in self.questions if q.type == "mcq")

    @property
    def theory_total(self) -> int:
        return sum(1 for q in self.questions if q.type == "theory")

    @property
    def answered(self) -> int:
        """Questions with an answer so far, of either kind."""
        return len(self.answers) + len(self.texts)

    # ---- answers --------------------------------------------------------------------------
    MAX_TEXT = 4000

    def answer_text(self, now: float, question_id: str, text: str) -> None:
        """Save or replace the typed answer to a theory question. An empty answer clears it."""
        self._open(now)
        q = next((x for x in self.questions if x.id == question_id), None)
        if q is None:
            raise ValueError("unknown question")
        if q.type != "theory":
            raise ValueError("this question is answered by choosing an option")
        if len(text) > self.MAX_TEXT:
            raise ValueError("the answer is too long (at most %d characters)" % self.MAX_TEXT)
        cleaned = text.strip()
        if cleaned:
            self.texts[q.id] = cleaned
        else:
            self.texts.pop(q.id, None)

    def answer(self, now: float, question_id: str, shown_positions: Sequence[int]) -> None:
        """Save or replace the answer to one question. `shown_positions` are positions in the list the candidate saw."""
        self._open(now)
        q = next((x for x in self.questions if x.id == question_id), None)
        if q is None:
            raise ValueError("unknown question")
        if q.type != "mcq":
            raise ValueError("this question takes a typed answer")
        order = self.option_order[q.id]
        picked = sorted({int(p) for p in shown_positions})
        if any(p < 0 or p >= len(order) for p in picked):
            raise ValueError("unknown option")
        if len(picked) > 1 and len(q.answer) == 1:
            raise ValueError("this question takes one answer")
        original = sorted(order[p] for p in picked)
        if original:
            self.answers[q.id] = original
        else:
            self.answers.pop(q.id, None)  # clearing an answer

    def submit(self, now: float) -> McqResult:
        self.tick(now)
        if self.result is not None:
            return self.result  # idempotent
        if self.started_at is None:
            raise ValueError("the multiple-choice round has not started")
        return self._grade(auto=False)

    def _grade(self, auto: bool) -> McqResult:
        by_q: Dict[str, bool] = {}
        by_skill: Dict[str, Dict[str, int]] = {}
        for q in self.questions:
            if q.type != "mcq":
                continue  # theory answers are rated by the scorer
            ok = sorted(self.answers.get(q.id, [])) == sorted(q.answer)
            by_q[q.id] = ok
            e = by_skill.setdefault(q.skill, {"correct": 0, "total": 0})
            e["total"] += 1
            e["correct"] += 1 if ok else 0
        self.result = McqResult(sum(by_q.values()), len(by_q), by_q, by_skill, auto, self.theory_total, len(self.texts))
        return self.result

    # ---- what the candidate may see -------------------------------------------------------
    def candidate_view(self, now: float) -> List[Dict[str, Any]]:
        out = []
        for q in self.questions:
            if q.type == "theory":
                out.append({"id": q.id, "type": "theory", "text": q.text, "multi": False, "skill": q.skill, "options": [],
                            "selected": [], "answer_text": self.texts.get(q.id, "")})
                continue
            order = self.option_order[q.id]
            chosen = self.answers.get(q.id, [])
            out.append({"id": q.id, "type": "mcq", "text": q.text, "multi": len(q.answer) > 1, "skill": q.skill,
                        "options": [q.options[i] for i in order],
                        "selected": [pos for pos, i in enumerate(order) if i in chosen], "answer_text": ""})
        return out
