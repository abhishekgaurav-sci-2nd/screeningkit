"""Spoken question loop (features F11, F12, F22-F26, F28 later).

Server-authoritative sequence: ask a question, wait until the candidate opens the answer
window (timed, no grace), save the transcript exactly once (no retakes), then ask the next one.
Whether a late transcript is accepted after the window closes is limited to a short
FINALIZE_SECONDS so the browser can upload what was said before the deadline. Speaking after
the deadline is never captured.

Two ways to get the questions. Question bank mode: they are chosen when the interview is created.
Adaptive mode: only the first one is, and each next question is written after the candidate's answer
(harder after a strong answer, the same level after a weak one, a different topic after no answer) by an `AdaptiveFlow`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence

from .answer_window import AnswerWindow, WindowState
from .questions import Question
from .settings import Settings

FINALIZE_SECONDS = 15.0  # upload allowance after the window closes (assumption, to confirm)
log = logging.getLogger("screenkit")


class Phase(str, Enum):
    NOT_STARTED = "not_started"
    ASKING = "asking"  # question presented, window not open yet
    ANSWERING = "answering"  # window open
    AWAITING_ANSWER = "awaiting_answer"  # window closed, transcript not saved yet
    PREPARING = "preparing"  # adaptive mode: the answer is saved, the next question is being written
    DONE = "done"


@dataclass
class Turn:
    index: int
    question_id: str
    text: str
    transcript: Optional[str] = None
    source: Optional[str] = None  # "speech" or "typed" (an empty answer filled in later by Amazon Transcribe says "transcribe")
    no_response: bool = False
    window_close_reason: Optional[str] = None
    adaptive: Optional[Dict[str, Any]] = None  # adaptive mode: why the writer chose this question (difficulty, move, assessment of the last answer)


class Interview:
    def __init__(self, questions: Sequence[Question], settings: Settings, extra_time_pct: float = 0,
                 mode: str = "bank", flow: Any = None, total: Optional[int] = None) -> None:
        if not questions:
            raise ValueError("an interview needs at least one question")
        self.settings = settings
        self.extra_time_pct = extra_time_pct
        self.mode = mode  # "bank" or "adaptive"
        self.flow = flow  # writes the next question in adaptive mode
        self._questions = list(questions)
        self._by_id: Dict[str, Question] = {q.id: q for q in questions}
        self._total = total
        self.turns: List[Turn] = []
        self.phase = Phase.NOT_STARTED
        self.window: Optional[AnswerWindow] = None
        self._next_question = 0

    # --- flow ----------------------------------------------------------------------
    def start(self) -> Turn:
        if self.phase is not Phase.NOT_STARTED:
            raise ValueError("interview already started")
        return self._advance_to_next_question()

    def open_window(self, now: float) -> AnswerWindow:
        if self.phase is not Phase.ASKING:
            raise ValueError("no question is waiting for an answer window")
        s = self.settings
        self.window = AnswerWindow(s.answer_window_seconds, s.warning_seconds, s.pause_max_seconds, self.extra_time_pct)
        self.window.open(now)
        self.phase = Phase.ANSWERING
        return self.window

    def tick(self, now: float) -> List[str]:
        """Advance the window. Moves to AWAITING_ANSWER when it closes."""
        if self.window is None or self.phase is not Phase.ANSWERING:
            return []
        events = self.window.tick(now)
        if self.window.state is WindowState.CLOSED:
            self.phase = Phase.AWAITING_ANSWER
        return events

    def overdue(self, now: float) -> bool:
        """True when the window closed and nobody saved the answer within the allowance: the browser is gone (a refresh, a closed tab).
        Left alone this would never end: the answer is refused as too late, and the candidate is stuck on this question."""
        return (self.phase is Phase.AWAITING_ANSWER and self.window is not None and self.window.closed_at is not None
                and self.current is not None and self.current.transcript is None and now - self.window.closed_at > FINALIZE_SECONDS)

    def finalize_late(self, now: float, transcript: str = "", source: str = "whisper") -> Optional[Turn]:
        """Save an answer whose browser never sent it, with the words the server itself heard (or as no answer), and move on."""
        self.tick(now)
        if not self.overdue(now):
            raise ValueError("no overdue answer to save")
        turn = self.current
        turn.transcript = transcript.strip()  # type: ignore[union-attr]
        turn.source = source  # type: ignore[union-attr]
        turn.no_response = turn.transcript == ""  # type: ignore[union-attr]
        turn.window_close_reason = self.window.close_reason.value if self.window.close_reason else None  # type: ignore[union-attr]
        return self._advance_to_next_question()

    def submit(self, now: float, transcript: str, source: str = "speech") -> Optional[Turn]:
        """Save the answer exactly once and move on. Returns the next turn, or None when done."""
        if source not in ("speech", "typed", "whisper"):
            raise ValueError("source must be 'speech', 'typed' or 'whisper'")
        self.tick(now)
        turn = self.current
        if turn is None or turn.transcript is not None:
            raise ValueError("no open answer to save")
        if self.phase is Phase.ANSWERING:
            self.window.finish_early(now)  # type: ignore[union-attr]
            self.phase = Phase.AWAITING_ANSWER
        if self.phase is not Phase.AWAITING_ANSWER:
            raise ValueError("answer window was never opened")
        closed_at = self.window.closed_at or now  # type: ignore[union-attr]
        if now - closed_at > FINALIZE_SECONDS:
            raise ValueError("answer arrived too long after the window closed")

        turn.transcript = transcript.strip()
        turn.source = source
        turn.no_response = turn.transcript == ""
        turn.window_close_reason = self.window.close_reason.value if self.window.close_reason else None  # type: ignore[union-attr]

        return self._advance_to_next_question()

    def fill_transcript(self, index: int, text: str) -> bool:
        """Put words from Amazon Transcribe into an answer that arrived empty. A real answer is never overwritten."""
        text = text.strip()
        if not text or not 0 <= index < len(self.turns):
            return False
        turn = self.turns[index]
        if turn.transcript != "":
            return False
        turn.transcript, turn.source, turn.no_response = text, "transcribe", False
        return True

    # --- helpers -------------------------------------------------------------------
    @property
    def current(self) -> Optional[Turn]:
        return self.turns[-1] if self.turns and self.phase not in (Phase.DONE, Phase.PREPARING) else None

    @property
    def total_questions(self) -> int:
        return self._total or len(self._questions)

    @property
    def question_number(self) -> int:
        """1-based number of the question in progress."""
        return len(self.turns)

    def _advance_to_next_question(self) -> Optional[Turn]:
        self.window = None
        if self._next_question >= self.total_questions:
            self.phase = Phase.DONE
            return None
        if self._next_question >= len(self._questions):  # adaptive mode: the next question is written now
            return self._write_next_question()
        return self._open_turn(self._questions[self._next_question])

    def _open_turn(self, q: Question) -> Turn:
        decisions = getattr(self.flow, "decisions", None) or []
        turn = Turn(len(self.turns), q.id, q.text, adaptive=decisions[self._next_question] if self._next_question < len(decisions) else None)
        self._next_question += 1
        self.turns.append(turn)
        self.phase = Phase.ASKING
        return turn

    def _write_next_question(self) -> Optional[Turn]:
        """Ask the flow for the next question from what has been said so far. If it fails, the interview waits in PREPARING
        (the answer is already saved) and `prepare_next` tries again."""
        if self.flow is None:
            self.phase = Phase.PREPARING
            return None
        history = [(self._by_id[t.question_id], t.transcript or "") for t in self.turns if t.transcript is not None]
        try:
            question = self.flow.next(history)
        except Exception as exc:  # the model was unreachable or gave unusable output: the candidate waits, nothing is lost
            log.warning("adaptive question could not be written (%s)", type(exc).__name__)
            self.phase = Phase.PREPARING
            return None
        self._questions.append(question)
        self._by_id[question.id] = question
        return self._open_turn(question)

    def prepare_next(self) -> Optional[Turn]:
        """Try again to write the next question while the interview is waiting for it."""
        if self.phase is not Phase.PREPARING:
            raise ValueError("no question is being prepared")
        return self._advance_to_next_question()

    def transcript(self) -> List[dict]:
        return [t.__dict__.copy() for t in self.turns]
