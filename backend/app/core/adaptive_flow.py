"""Adaptive mode: the next scenario question is written from the role and from what the candidate has said so far.

An `AdaptiveFlow` belongs to one interview. It holds the brief the questions are written from (role, level, skills, job description,
hiring manager's notes: copied when the candidate's session was created, so later edits to the role change nothing for this
candidate) and the decision the writer made for each question (difficulty, the move it chose, how it judged the answer before).
It is saved with the session, so a restart or a reload continues where the candidate was.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from .adaptive import Exchange, RoleBrief
from .questions import Question


def brief_to_dict(b: RoleBrief) -> Dict[str, Any]:
    return {"title": b.title, "level": b.level, "skills": list(b.skills), "secondary_skills": list(b.secondary_skills),
            "scenario_count": b.scenario_count, "job_description": b.job_description, "notes": b.notes}


def brief_from_dict(d: Dict[str, Any]) -> RoleBrief:
    return RoleBrief(str(d["title"]), int(d["level"]), tuple(d.get("skills") or ()), str(d.get("job_description", "")), str(d.get("notes", "")),
                     tuple(d.get("secondary_skills") or ()), int(d.get("scenario_count", 3)))


class AdaptiveFlow:
    def __init__(self, writer: Any, brief: RoleBrief, decisions: Optional[List[Dict[str, Any]]] = None) -> None:
        self.writer = writer
        self.brief = brief
        self.decisions: List[Dict[str, Any]] = list(decisions or [])  # one per question written so far, in order

    def next(self, history: Sequence[Tuple[Question, str]]) -> Question:
        """The next question, from the questions asked so far and the answers given. Raises when the writer fails."""
        exchanges = [Exchange(q, answer, int(self.decisions[i].get("difficulty", 3)) if i < len(self.decisions) else 3)
                     for i, (q, answer) in enumerate(history)]
        question, decision = self.writer.next_scenario(self.brief, exchanges)
        self.decisions.append(decision)
        return question

    def to_dict(self) -> Dict[str, Any]:
        return {"brief": brief_to_dict(self.brief), "decisions": self.decisions}

    @classmethod
    def from_dict(cls, d: Dict[str, Any], writer: Any) -> "AdaptiveFlow":
        return cls(writer, brief_from_dict(d["brief"]), d.get("decisions") or [])
