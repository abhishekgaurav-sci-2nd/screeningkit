"""Saving and restoring live session objects as plain JSON (for the database).

A session holds live objects with timers and counters (interview, integrity monitor, coding step). The database
stores them as JSON documents. Each function pair here is explicit, so a stored session stays readable and a
code change cannot silently break old rows. Bump STATE_VERSION and add a migration step when a shape changes.
"""
from __future__ import annotations

import copy
from dataclasses import asdict
from typing import Any, Callable, Dict, Optional

from .answer_window import AnswerWindow, CloseReason, WindowState
from .coding import CodingRound, CodingTask, Submission, TaskWork, find_task, task_from_snapshot, task_snapshot
from .adaptive_flow import AdaptiveFlow
from .integrity import IntegrityEvent, IntegrityMonitor
from .interview import Interview, Phase, Turn
from .mcq import McqResult, McqRound
from .questions import Question, normal_type, parse_level
from .runner import CodeRunner, TestResult
from .settings import Settings
from .typing_analysis import InputEvent

STATE_VERSION = 1


# ---- Settings --------------------------------------------------------------------------------
def settings_to_dict(s: Settings) -> Dict[str, Any]:
    return asdict(s)


_OLD_BANDS = ((80, "Strong"), (60, "Good"), (40, "Borderline"), (0, "Weak"))  # the placeholder bands used before the decision


def settings_from_dict(d: Dict[str, Any]) -> Settings:
    d = dict(d)
    d["dimensions"] = tuple(d["dimensions"])
    if "coding_languages" in d:
        d["coding_languages"] = tuple(d["coding_languages"])
    d["bands"] = tuple((int(t), str(n)) for t, n in d["bands"])
    if d["bands"] == _OLD_BANDS:  # a copy saved before the bands were decided gets the decided ones
        d["bands"] = Settings().bands
    known = set(Settings.__dataclass_fields__)  # ignore keys from a newer or older version
    return Settings(**{k: v for k, v in d.items() if k in known})


# ---- Answer window ---------------------------------------------------------------------------
def window_to_dict(w: AnswerWindow) -> Dict[str, Any]:
    return {
        "duration": w.duration, "warning_seconds": w.warning_seconds, "pause_max_seconds": w.pause_max_seconds,
        "state": w.state.value, "close_reason": w.close_reason.value if w.close_reason else None,
        "deadline": w._deadline, "warned": w._warned, "paused_at": w._paused_at,
        "remaining_at_pause": w._remaining_at_pause, "pause_used": w._pause_used, "closed_at": w.closed_at,
    }


def window_from_dict(d: Dict[str, Any]) -> AnswerWindow:
    w = AnswerWindow(d["duration"], d["warning_seconds"], d["pause_max_seconds"])  # duration already includes extra time
    w.state = WindowState(d["state"])
    w.close_reason = CloseReason(d["close_reason"]) if d["close_reason"] else None
    w._deadline, w._warned, w._paused_at = d["deadline"], d["warned"], d["paused_at"]
    w._remaining_at_pause, w._pause_used, w.closed_at = d["remaining_at_pause"], d["pause_used"], d["closed_at"]
    return w


# ---- Interview -------------------------------------------------------------------------------
def question_to_dict(q: Question) -> Dict[str, Any]:
    return {"id": q.id, "text": q.text, "skill": q.skill, "level": q.level, "rubric": list(q.rubric), "type": q.type,
            "cluster": q.cluster, "options": list(q.options), "answer": list(q.answer), "minutes": q.minutes, "status": q.status}


def question_from_dict(d: Dict[str, Any]) -> Question:
    # Sessions saved before the bank had types, clusters and numeric levels still load (level words become numbers).
    return Question(d["id"], d["text"], d["skill"], parse_level(d["level"], clamp=True), tuple(d["rubric"]), normal_type(d.get("type")) or "scenario",
                    d.get("cluster", ""), tuple(d.get("options", ())), tuple(d.get("answer", ())), float(d.get("minutes", 0)),
                    d.get("status", "approved"))


def interview_to_dict(iv: Interview) -> Dict[str, Any]:
    return {
        "settings": settings_to_dict(iv.settings), "extra_time_pct": iv.extra_time_pct,
        "questions": [question_to_dict(q) for q in iv._questions],  # frozen: the candidate keeps the questions they saw
        "turns": [dict(t.__dict__) for t in iv.turns], "phase": iv.phase.value, "next_question": iv._next_question,
        "window": window_to_dict(iv.window) if iv.window is not None else None,
        "mode": iv.mode, "total": iv._total, "flow": iv.flow.to_dict() if iv.flow is not None else None,
    }


def interview_from_dict(d: Dict[str, Any], writer: Any = None) -> Interview:
    flow = AdaptiveFlow.from_dict(d["flow"], writer) if d.get("flow") and writer is not None else None
    iv = Interview([question_from_dict(q) for q in d["questions"]], settings_from_dict(d["settings"]), d["extra_time_pct"],
                   mode=d.get("mode", "bank"), flow=flow, total=d.get("total"))
    known = set(Turn.__dataclass_fields__)  # sessions saved before follow-ups were removed carry fields that no longer exist
    iv.turns = [Turn(**{k: v for k, v in t.items() if k in known}) for t in d["turns"]]
    iv.phase = Phase(d["phase"])
    iv._next_question = d["next_question"]
    iv.window = window_from_dict(d["window"]) if d["window"] is not None else None
    return iv


# ---- Integrity monitor -----------------------------------------------------------------------
def monitor_to_dict(m: IntegrityMonitor) -> Dict[str, Any]:
    return {"settings": settings_to_dict(m.settings), "events": [dict(e.__dict__) for e in m.events],
            "counts": dict(m.counts), "ended": m.ended, "ended_by": m.ended_by, "reinstatements": list(m.reinstatements)}


def monitor_from_dict(d: Dict[str, Any]) -> IntegrityMonitor:
    m = IntegrityMonitor(settings_from_dict(d["settings"]))
    m.events = [IntegrityEvent(**e) for e in d["events"]]
    m.counts = dict(d["counts"])
    m.ended, m.ended_by, m.reinstatements = d["ended"], d["ended_by"], list(d["reinstatements"])
    return m


# ---- Coding ----------------------------------------------------------------------------------
def _result_to_dict(r: TestResult) -> Dict[str, Any]:
    return {"index": r.index, "passed": r.passed, "hidden": r.hidden, "actual": r.actual, "error": r.error}


def _task_by_id(task_id: str) -> CodingTask:
    return find_task(task_id)


def _submission_to_dict(sub: Optional[Submission]) -> Optional[Dict[str, Any]]:
    if sub is None:
        return None
    return {"code": sub.code, "auto_submitted": sub.auto_submitted, "visible_passed": sub.visible_passed,
            "visible_total": sub.visible_total, "hidden_passed": sub.hidden_passed, "hidden_total": sub.hidden_total,
            "results": [_result_to_dict(r) for r in sub.results]}


def _submission_from_dict(s: Optional[Dict[str, Any]]) -> Optional[Submission]:
    if s is None:
        return None
    return Submission(s["code"], s["auto_submitted"], s["visible_passed"], s["visible_total"], s["hidden_passed"],
                      s["hidden_total"], [TestResult(**r) for r in s["results"]])


def coding_round_to_dict(c: CodingRound) -> Dict[str, Any]:
    return {"kind": "round", "pick": c.pick, "languages": list(c.languages), "window": window_to_dict(c.window), "order": list(c.order), "final": list(c.final),
            "tasks": {i: task_snapshot(w.task) for i, w in c.work.items() if w.task.mode == "stdio"},  # the questions as the candidate got them
            "started_at": c.started_at, "graded": c.graded, "auto_submitted": c.auto_submitted,
            "work": {i: {"saved_code": w.saved_code, "language": w.language, "drafts": w.drafts, "edited_at": w.edited_at, "last_run": w.last_run,
                         "input_events": [dict(e.__dict__) for e in w.input_events], "submission": _submission_to_dict(w.submission)}
                     for i, w in c.work.items()}}


def coding_round_from_dict(d: Dict[str, Any], runner: CodeRunner) -> CodingRound:
    snapshots = d.get("tasks", {})
    tasks = [task_from_snapshot(snapshots[i]) if i in snapshots else _task_by_id(i) for i in d["order"]]
    w = d["window"]
    r = CodingRound(tasks, d["pick"], int(w["duration"]), w["warning_seconds"], runner, w["pause_max_seconds"], 0, d.get("languages", ()))
    r.window = window_from_dict(w)
    r.final, r.started_at, r.graded, r.auto_submitted = list(d["final"]), d["started_at"], d["graded"], d["auto_submitted"]
    for i, wd in d["work"].items():
        work = r.work[i]
        work.saved_code, work.edited_at, work.last_run = wd["saved_code"], wd["edited_at"], wd["last_run"]
        work.language, work.drafts = wd.get("language") or work.task.language, dict(wd.get("drafts", {}))
        work.input_events = [InputEvent(**e) for e in wd["input_events"]]
        work.submission = _submission_from_dict(wd["submission"])
    return r


def mcq_to_dict(m: McqRound) -> Dict[str, Any]:
    res = m.result
    return {"questions": [question_to_dict(q) for q in m.questions], "option_order": m.option_order, "window": window_to_dict(m.window),
            "started_at": m.started_at, "answers": m.answers, "texts": m.texts,
            "result": None if res is None else {"correct": res.correct, "total": res.total, "by_question": res.by_question,
                                                "by_skill": res.by_skill, "auto_submitted": res.auto_submitted,
                                                "theory_total": res.theory_total, "theory_answered": res.theory_answered}}


def mcq_from_dict(d: Dict[str, Any]) -> McqRound:
    qs = [question_from_dict(q) for q in d["questions"]]
    w = d["window"]
    m = McqRound(qs, "restore", int(w["duration"]), w["warning_seconds"])
    m.questions = qs  # keep the stored order and option order, not a fresh shuffle
    m.option_order = {k: list(v) for k, v in d["option_order"].items()}
    m.window = window_from_dict(w)
    m.started_at, m.answers = d["started_at"], {k: list(v) for k, v in d["answers"].items()}
    m.texts = dict(d.get("texts", {}))
    r = d["result"]
    m.result = None if r is None else McqResult(r["correct"], r["total"], dict(r["by_question"]), {k: dict(v) for k, v in r["by_skill"].items()},
                                                r["auto_submitted"], r.get("theory_total", 0), r.get("theory_answered", 0))
    return m


# ---- Whole session ---------------------------------------------------------------------------
def state_to_json(s: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "v": STATE_VERSION,
        "role_id": s["role_id"], "invitation_id": s["invitation_id"], "candidate_name": s["candidate_name"],
        "candidate_email": s["candidate_email"], "extra_time_pct": s["extra_time_pct"], "started_at": s["started_at"],
        "test_started_at": s.get("test_started_at"),  # when the first round really began (started_at is when the link was opened)
        "settings": settings_to_dict(s["settings"]),
        "monitor": monitor_to_dict(s["monitor"]), "interview": interview_to_dict(s["interview"]),
        "coding": None if s.get("coding") is None else coding_round_to_dict(s["coding"]),
        "mcq": mcq_to_dict(s["mcq"]) if s.get("mcq") is not None else None,
        "setup": s.get("setup"), "video": s.get("video"), "scorecard": s.get("scorecard"),
        "overrides": s.get("overrides", {}), "decisions": s.get("decisions", []),
        "identity": s.get("identity"),  # same-person check scores (no pictures); None when face match is off
        "consent": s.get("consent"),  # what the candidate agreed to on the welcome page, and when (core/consent.py)
    }


def state_from_json(d: Dict[str, Any], runner: CodeRunner, writer: Any = None) -> Dict[str, Any]:
    if d.get("v") != STATE_VERSION:
        raise ValueError("unsupported session state version: %r" % d.get("v"))
    d = copy.deepcopy(d)  # live objects must not share nested dictionaries with the stored row, or changes go unnoticed
    settings = settings_from_dict(d["settings"])
    state: Dict[str, Any] = {
        "role_id": d["role_id"], "invitation_id": d["invitation_id"], "candidate_name": d["candidate_name"],
        "candidate_email": d["candidate_email"], "extra_time_pct": d["extra_time_pct"], "started_at": d["started_at"],
        "test_started_at": d.get("test_started_at"),
        "settings": settings, "monitor": monitor_from_dict(d["monitor"]),
        "interview": interview_from_dict(d["interview"], writer),
        "setup": d.get("setup"), "video": d.get("video"), "scorecard": d.get("scorecard"),
        "overrides": d.get("overrides", {}), "decisions": d.get("decisions", []),
        "identity": d.get("identity"), "consent": d.get("consent"),
    }
    if d.get("coding") is not None and d["coding"].get("kind") == "round":  # a session saved by the removed single-question plan loads without its coding step
        state["coding"] = coding_round_from_dict(d["coding"], runner)
    if d.get("mcq") is not None:
        state["mcq"] = mcq_from_dict(d["mcq"])
    return state
