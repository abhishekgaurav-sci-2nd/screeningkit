"""Shapes shared by the AI features. Kept here so the features do not depend on the backend."""
from __future__ import annotations

from typing import Protocol, Sequence


class QuestionLike(Protocol):
    """What the AI features need to know about a question. The backend's Question has these fields."""

    id: str
    text: str
    rubric: Sequence[str]  # one description per rating, from 1 (weak) to 4 (strong)
