"""AI-written interview questions for the adaptive interview mode: the backend's side.

The writer itself (prompts, parsing, validation, retries, the Bedrock call) lives in the AI package at
ai/question_writer/writer.py, where it can be built and tested on its own. This module keeps the names the rest of the
backend uses and turns each question the model writes into the backend's own Question.
"""
from __future__ import annotations

from typing import Callable, Optional

from ai.question_writer.writer import AdaptiveError, Exchange, RoleBrief, WrittenQuestion  # noqa: F401 (used by api.py, adaptive_flow.py)
from ai.question_writer.writer import LLMQuestionWriter as _Writer
from ai.question_writer.writer import build_writer as _build_writer

from .questions import Question


def to_question(q: WrittenQuestion) -> Question:
    return Question(id=q.id, text=q.text, skill=q.skill, level=q.level, rubric=q.rubric, type=q.type, cluster=q.cluster,
                    options=q.options, answer=q.answer, minutes=q.minutes, status=q.status)


class LLMQuestionWriter(_Writer):
    """The AI question writer, returning the backend's Question objects."""

    def __init__(self, complete: Callable[..., str], name: str = "llm") -> None:
        super().__init__(complete, name, make_question=to_question)


def build_writer() -> Optional[_Writer]:
    """Claude on Bedrock when BEDROCK_MODEL_ID is set and boto3 imports, otherwise None. Returns backend Questions."""
    return _build_writer(make_question=to_question)
