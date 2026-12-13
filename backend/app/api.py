"""HTTP API. Thin layer over app.core, storage in the database (app/db.py) through a per-request unit of work.

The same endpoints are mounted twice (see app/main.py): once for production data, and once under /demo for the
separate demo sandbox with its own database. Which one a request uses is decided before it reaches these functions.
"""
import logging
import os
import random
import io
import zipfile
import re
import secrets
import threading
import time
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import demo_data
from .clientip import client_ip
from .emailcheck import is_valid_email
from .context import ROLES, SESSIONS, current, current_actor, set_actor, uow
from .core import consent as consent_text
from .core import scorecard_service
from dataclasses import replace

from .core.coding import CodingRound, problem_to_raw, select_problems, stdio_tasks, tasks_for
from .core.ics import build_ics
from .core.adaptive import AdaptiveError, RoleBrief
from .core.adaptive_flow import AdaptiveFlow
from .mailer import invitation_message, slot_text
from .resume import extract_text, parse_resume
from .core import pipeline
from .core.integrity import IntegrityMonitor
from .core.interview import Interview, Phase, Turn
from .core.invites import InviteError
from .core.languages import language
from .core.mcq import McqRound
from . import bank as question_bank
from .core.questions import KNOWLEDGE_TYPES, LEVEL_LABELS, LEVELS, QUESTION_TYPES, STATUSES, coverage_gaps, select_questions, suggest_skills
from .core.runner import RunnerUnavailable
from .core.serialize import state_from_json
from .core.settings import ADMIN_EDITABLE, ADMIN_KEYS, ADMIN_TOGGLES, BAND_NOTES, Settings, resolve
from .core.status import STATUS_ORDER, effective_status, session_status
from .core.typing_analysis import InputEvent, analyze
from .users import DEMO_USER, DEV_USER, User

router = APIRouter()  # every endpoint: mounted for production, and again for the demo sandbox
demo_router = APIRouter()  # sandbox helpers: mounted only inside the demo sandbox

MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_LISTENING_SOCKETS = int(os.environ.get("LISTEN_MAX_SOCKETS", "8"))  # live-listening sockets at once; keep it equal to the AI service's AI_SERVICE_MAX_CONCURRENCY (8)
_status = session_status


class _InvitesView:
    """The invitation service of the store this request uses."""

    def __getattr__(self, name: str) -> Any:
        return getattr(current().invites, name)


INVITES = _InvitesView()


class RoleIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    client_id: str = Field(min_length=1, max_length=32)  # required: the client the role is for
    client_req_number: str = Field(default="", max_length=60)  # the client's own requirement number, optional
    status: str = Field(default="open", pattern="^(open|closed)$")  # a closed requirement is no longer being filled
    skills: List[str] = []  # primary skills, required: about 70% of the questions
    secondary_skills: List[str] = []  # optional: about 30% of the questions
    level: int = Field(default=2, ge=1, le=3)  # difficulty level of the role: 1 freshers, 2 mid (3 to 5 years), 3 expert (6+ years)
    cluster: str = Field(default="", max_length=40)  # skill cluster, for example backend-java
    notes: str = ""  # the hiring manager's notes
    job_description: str = Field(min_length=20, max_length=20000)  # required: adaptive interviews are written from it
    overrides: Optional[Dict[str, Any]] = None


class InviteIn(BaseModel):
    candidate_id: Optional[str] = Field(default=None, max_length=32)  # an existing candidate (found by search or just added)
    candidate_name: str = Field(default="", max_length=200)  # without candidate_id: the name and email find or make the candidate
    candidate_email: str = Field(default="", max_length=320)
    link_mode: str = Field(default="scheduled", pattern="^(scheduled|open)$")  # scheduled: a date and time. open: a test link valid for 24 hours from now
    slot_start: Optional[datetime] = None  # required for a scheduled invitation
    expires_at: Optional[datetime] = None
    extra_time_pct: int = Field(default=0, ge=0, le=300)
    skills: List[str] = Field(default=[], max_length=15)  # the candidate's own skills from their resume (empty: use the role's)
    send_email: bool = True  # email the candidate their link (only when email is set up)
    interview_mode: str = Field(default="bank", pattern="^(adaptive|bank)$")  # chosen when inviting: random bank questions, or questions the AI writes and adapts


class RedeemIn(BaseModel):
    token: str = Field(max_length=200)


class EventIn(BaseModel):
    type: str = Field(max_length=40)
    t: float = Field(default=0.0, ge=0, le=86400, allow_inf_nan=False)  # seconds since the session clock started (client reported): a real time, within a day
    duration: float = Field(default=0.0, ge=0, le=7200, allow_inf_nan=False)


SESSION_COOKIE = "screenkit_session"
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def current_user(request: Request) -> User:
    """Who is signed in. Used by the sign-in endpoints themselves. Raises 401 when nobody is."""
    ctx = current()
    if ctx.demo:  # the demo sandbox is open to anyone with the link and holds only fake data
        set_actor("demo")
        return DEMO_USER
    if ctx.config.auth_disabled:  # development and tests only: refused in production by Config
        set_actor("dev")
        return DEV_USER
    user = ctx.auth.session_user(request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise HTTPException(401, {"reason": "sign_in_required"})
    # A browser will not add this header on a cross-site request without the site's permission, which closes CSRF.
    if request.method not in _SAFE_METHODS and request.headers.get("x-requested-with") != "screenkit":
        raise HTTPException(403, {"reason": "missing_request_header"})
    set_actor(user.email)
    return user


def staff(*roles: str):
    """Dependency for staff routes: signed in, password changed, authenticator set up when required, role allowed."""

    def dependency(request: Request) -> User:
        user = current_user(request)
        ctx = current()
        if not ctx.demo and not ctx.config.auth_disabled:
            if user.must_change_password:
                raise HTTPException(403, {"reason": "password_change_required"})
            if ctx.auth.mfa_required_for(user) and not user.totp_enabled:
                raise HTTPException(403, {"reason": "mfa_setup_required"})
        if roles and user.role not in roles:
            raise HTTPException(403, {"reason": "role_not_allowed"})
        request.state.user = user
        return user

    return dependency


RECRUITER = [Depends(staff("admin", "recruiter"))]  # candidate data: recruiters and admins
ADMIN = [Depends(staff("admin"))]
# The question bank: admins, and subject-matter experts (SME). An SME sees the questions and approves drafts, nothing else (see _sme_may_only_approve_drafts).
QUESTION_REVIEW = [Depends(staff("admin", "sme"))]
BANK_SUMMARY = [Depends(staff("admin", "recruiter", "sme"))]  # the counts the role form and the question bank page both show


def _ts(dt: datetime) -> float:
    if dt.tzinfo is None:
        raise HTTPException(422, "datetimes must include a timezone, for example 2026-12-01T09:30:00Z")
    return dt.timestamp()


def _session(session_id: str) -> Dict[str, Any]:
    """The session for changing: locked for this request and saved when it ends."""
    s = SESSIONS.get(session_id)
    if s is None:
        raise HTTPException(404, "unknown session")
    return s


def _peek(session_id: str) -> Dict[str, Any]:
    """The session for reading only: no lock, nothing saved."""
    s = SESSIONS.peek(session_id)
    if s is None:
        raise HTTPException(404, "unknown session")
    return s


def _all_states() -> Dict[str, Dict[str, Any]]:
    """The summary of every session, for the dashboard and the candidate lists (see _session_parts)."""
    return _session_parts()


def _session_parts() -> Dict[str, Dict[str, Any]]:
    """What the dashboard shows about each session, kept between calls. A session's stored data is large, and rebuilding all of them on
    every dashboard refresh grew with the whole history (1.3 seconds at 1,200 sessions). Now only a session that was saved since the last
    call is read and rebuilt; the rest come from memory. A session's version goes up on every save, so a change always shows."""
    ctx = current()
    versions = ctx.store.session_versions()
    with ctx.session_parts_lock:
        cache = ctx.session_parts
        for sid in [k for k in cache if k not in versions]:  # deleted sessions
            del cache[sid]
        changed = [sid for sid, v in versions.items() if sid not in cache or cache[sid][0] != v]
    if changed:
        fresh = {}
        for sid, (version, raw) in ctx.store.session_states_of(changed).items():
            fresh[sid] = (version, _state_parts(state_from_json(raw, ctx.runner, ctx.writer)))
        with ctx.session_parts_lock:
            cache.update(fresh)
    with ctx.session_parts_lock:
        return {sid: parts for sid, (_, parts) in cache.items()}


def _state_parts(s: Dict[str, Any]) -> Dict[str, Any]:
    """The part of a dashboard row that comes from the session itself (the rest comes from the invitation and the role)."""
    iv: Interview = s["interview"]
    m: IntegrityMonitor = s["monitor"]
    c: Any = s.get("coding")
    mcq: Optional[McqRound] = s.get("mcq")
    parts: Dict[str, Any] = {"started_at": s.get("started_at") or 0, "status": _status(s), "score": None,
                             "test_started_at": s.get("test_started_at") or s.get("started_at") or 0,  # sessions from before it was recorded: when the link was opened
                             "extra_time_pct": s.get("extra_time_pct", 0),
                             "interview": {"answered": sum(1 for t in iv.turns if t.transcript), "total": iv.total_questions}}  # an empty answer is no answer
    if mcq is not None:
        r = mcq.result
        parts["mcq"] = {"submitted": mcq.done, "answered": mcq.answered, "total": len(mcq.questions),
                        "correct": r.correct if r else None, "mcq_total": mcq.mcq_total, "theory_total": mcq.theory_total}
    parts["coding"] = None
    if isinstance(c, CodingRound):
        counted = [c.work[i] for i in (c.counted_ids() if not c.done else c.final)]
        subs = [w.submission for w in counted if w.submission]
        parts["coding"] = {"submitted": c.done, "task": ", ".join(w.task.title for w in counted),
                           "visible_passed": sum(x.visible_passed for x in subs) if subs else None,
                           "visible_total": sum(len(w.task.visible) for w in counted),
                           "hidden_passed": sum(x.hidden_passed for x in subs) if subs else None,
                           "hidden_total": sum(len(w.task.hidden) for w in counted)}
    card = s.get("scorecard")
    if card is not None:
        view = scorecard_service.assemble(card, s.get("overrides", {}), s["settings"], iv.total_questions)
        parts["score"] = {"total": view["total"], "band": view["band"], "band_note": view["band_note"], "needs_review": view["needs_review"],
                          "is_placeholder": view["scorer"]["is_placeholder"]}
    decisions = s.get("decisions", [])
    parts["decision"] = decisions[-1]["decision"] if decisions else None
    parts["integrity"] = {"warnings": sum(m.counts.values()), "ended": m.ended,
                          "typing_flags": len(c.typing_report()["flags"]) if c is not None else 0}  # type: ignore[arg-type]
    return parts


@router.get("/settings/defaults", dependencies=RECRUITER)
def settings_defaults() -> Dict[str, Any]:
    ctx = current()
    return {**asdict(ctx.defaults), "email_enabled": bool(ctx.mailer and ctx.mailer.enabled), "adaptive_available": ctx.writer is not None,
            "band_notes": BAND_NOTES,
            "editable": {**{k: {"min": lo, "max": hi} for k, (lo, hi) in ADMIN_EDITABLE.items()}, **{k: {"toggle": True} for k in ADMIN_TOGGLES}}}


class DefaultsIn(BaseModel):
    looking_away_limit: Optional[int] = None  # warnings before the session ends
    looking_away_min_seconds: Optional[float] = None  # a look away shorter than this is not counted
    tab_switch_limit: Optional[int] = None
    tab_away_seconds: Optional[int] = None  # staying away from the test window this long ends the test
    reinstate_allowed: Optional[bool] = None  # a reviewer can reinstate a session that ended
    join_early_seconds: Optional[int] = None  # a scheduled link opens this long before the slot
    join_late_seconds: Optional[int] = None  # a scheduled link closes this long after the slot
    open_link_seconds: Optional[int] = None  # a test link works for this long from when it is sent


@router.put("/settings/defaults", dependencies=ADMIN)
def update_settings_defaults(body: DefaultsIn) -> Dict[str, Any]:
    """Change a platform setting. Only the settings listed in ADMIN_EDITABLE can be changed, and only within their range. Tests that
    start after this use the new value; a test already under way keeps the value it started with."""
    ctx = current()
    if ctx.demo:
        raise HTTPException(409, "Settings cannot be changed in the demo.")
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    if not changes:
        raise HTTPException(422, "Nothing to change.")
    for key, value in changes.items():
        if key in ADMIN_EDITABLE:
            lo, hi = ADMIN_EDITABLE[key]
            if not lo <= value <= hi:
                raise HTTPException(422, "%s must be between %g and %g." % (key.replace("_", " ").capitalize(), lo, hi))
    old = {k: getattr(ctx.defaults, k) for k in changes}
    try:
        ctx.defaults = resolve(ctx.defaults, changes)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    ctx.invites.settings = ctx.defaults  # link opening and closing times follow the new values for invitations made from now on
    ctx.store.set_app_settings(changes, current_actor())
    ctx.audit("settings.update", None, {"old": old, "new": changes})
    return settings_defaults()


class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(default="", max_length=320)  # optional
    status: str = Field(default="active", pattern="^(active|inactive)$")




def _client_fields(body: ClientIn, exclude_id: Optional[str] = None) -> Tuple[str, str]:
    name, email = " ".join(body.name.split()), body.email.strip()
    if not name:
        raise HTTPException(422, "Enter the account name.")
    if email and not is_valid_email(email):
        raise HTTPException(422, "Enter a valid email address, like name@company.com, or leave it empty.")
    if any(c["name"].lower() == name.lower() and c["id"] != exclude_id for c in current().store.list_clients()):
        raise HTTPException(409, "A client with this account name already exists.")
    return name, email


def _client_view(c: Dict[str, Any], requirements: int) -> Dict[str, Any]:
    return {"id": c["id"], "name": c["name"], "email": c["email"], "status": c["status"], "requirements": requirements,
            "created_at": c["created_at"]}


@router.get("/clients", dependencies=RECRUITER)
def list_clients() -> Dict[str, Any]:
    """Every client by name, with how many requirements (roles) each has."""
    counts = current().store.roles_per_client()
    return {"clients": [_client_view(c, counts.get(c["id"], 0)) for c in current().store.list_clients()]}


@router.post("/clients", dependencies=RECRUITER)
def create_client(body: ClientIn) -> Dict[str, Any]:
    name, email = _client_fields(body)
    client = {"id": uuid.uuid4().hex, "name": name, "email": email, "status": body.status}
    current().store.add_client(client)
    current().audit("client.create", client["id"], {"name": name})
    return _client_view(current().store.get_client(client["id"]), 0)


@router.put("/clients/{client_id}", dependencies=RECRUITER)
def update_client(client_id: str, body: ClientIn) -> Dict[str, Any]:
    if current().store.get_client(client_id) is None:
        raise HTTPException(404, "unknown client")
    name, email = _client_fields(body, client_id)
    current().store.update_client(client_id, name, email, body.status)
    current().audit("client.update", client_id, {"name": name, "status": body.status})
    return _client_view(current().store.get_client(client_id), current().store.roles_per_client().get(client_id, 0))


@router.delete("/clients/{client_id}", dependencies=ADMIN)
def delete_client(client_id: str) -> Dict[str, Any]:
    client = current().store.get_client(client_id)
    if client is None:
        raise HTTPException(404, "unknown client")
    n = current().store.roles_per_client().get(client_id, 0)
    if n:
        raise HTTPException(409, "%s has %d requirement%s, so it cannot be deleted. Set it to Inactive instead." % (client["name"], n, "" if n == 1 else "s"))
    current().store.delete_client(client_id)
    current().audit("client.delete", client_id, {"name": client["name"]})
    return {"deleted": True}


def _role_client(client_id: str, keep: Optional[str] = None) -> Dict[str, Any]:
    """The client a role is for. A new role needs an active client; an existing role may stay with its (now inactive) client."""
    client = current().store.get_client(client_id)
    if client is None:
        raise HTTPException(422, "Choose a client from the list.")
    if client["status"] != "active" and client_id != keep:
        raise HTTPException(422, "%s is inactive. Only active clients can receive new requirements." % client["name"])
    return client


# ---------------------------------------------------------------------------------------------
# The client's page: its rounds, the result marked at each round, and the candidates sent to it
# ---------------------------------------------------------------------------------------------
class RoundIn(BaseModel):
    id: Optional[str] = Field(default=None, max_length=32)  # absent for a new round
    name: str = Field(min_length=1, max_length=40)
    active: bool = True


class RoundsIn(BaseModel):
    rounds: List[RoundIn] = Field(max_length=15)  # every round, in the wanted order, removed ones included


class MarkIn(BaseModel):
    result: Optional[str] = None  # None removes the mark
    when_at: Optional[float] = Field(default=None, ge=946684800, le=4102444800, allow_inf_nan=False)  # when a scheduled round happens (epoch seconds, years 2000 to 2100)


def _requirement_numbers() -> Dict[str, str]:
    """REQ-0001, REQ-0002 ... in the order the roles were created (roles are never deleted, so a number never moves)."""
    ordered = sorted(ROLES.items(), key=lambda kv: kv[1].get("created_at") or 0)
    return {rid: "REQ-%04d" % (i + 1) for i, (rid, _) in enumerate(ordered)}


def _client_or_404(client_id: str) -> Dict[str, Any]:
    client = current().store.get_client(client_id)
    if client is None:
        raise HTTPException(404, "unknown client")
    return client


def _journey_rows(client_id: str, role_id: Optional[str] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(rounds, one row per invitation sent to this client's roles). Each row has the candidate, the score, the journey and the status."""
    store = current().store
    rounds = store.client_rounds(client_id)
    order = [r["id"] for r in rounds]
    roles = {rid: r for rid, r in ROLES.items() if r.get("client_id") == client_id}
    invites = [i for i in INVITES.all() if i.role_id in roles and (role_id is None or i.role_id == role_id)]
    states = _all_states()
    marks = store.journey_marks([i.id for i in invites])
    rows = []
    for inv in invites:
        row = _row(inv, states.get(inv.session_id) if inv.session_id else None, roles[inv.role_id])
        mine = marks.get(inv.id, {})
        shown = pipeline.journey(order, {rid: m["result"] for rid, m in mine.items()})
        status, at = pipeline.client_status([(rid, mine[rid]["result"]) for rid in order if rid in mine])
        row.update({"submitted_at": inv.created_at, "client_req_number": roles[inv.role_id].get("client_req_number", ""),
                    "journey": {rid: {"state": shown[rid], "when_at": mine.get(rid, {}).get("when_at")} for rid in order},
                    "client_status": status, "client_status_round": at,
                    "updated_at": max([m["updated_at"] for m in mine.values()], default=inv.created_at)})
        rows.append(row)
    rows.sort(key=lambda r: r["submitted_at"], reverse=True)
    return rounds, rows


@router.get("/clients/{client_id}/overview", dependencies=RECRUITER)
def client_overview(client_id: str, role_id: Optional[str] = None) -> Dict[str, Any]:
    client = _client_or_404(client_id)
    rounds, rows = _journey_rows(client_id, role_id)
    numbers = _requirement_numbers()
    mine = [(rid, r) for rid, r in ROLES.items() if r.get("client_id") == client_id]
    invited = Counter(i.role_id for i in INVITES.all())
    requirements = sorted(({"id": rid, "title": r["title"], "client_req_number": r.get("client_req_number", ""), "req_no": numbers[rid],
                            "status": r.get("status", "open"), "candidates": invited.get(rid, 0), "created_at": r.get("created_at") or 0}
                           for rid, r in mine), key=lambda x: x["created_at"])
    return {
        "client": {"id": client["id"], "name": client["name"], "email": client["email"], "status": client["status"]},
        "rounds": rounds,
        "stats": {"open_requirements": sum(1 for x in requirements if x["status"] == "open"), "total_requirements": len(requirements),
                  "test_links_sent": len(rows), "attended": sum(1 for r in rows if r["status"] == "completed"),  # finished the test
                  "opened_not_finished": sum(1 for r in rows if r["session_id"] and r["status"] not in ("completed", "ended")),
                  "selections": sum(1 for r in rows if r["client_status"] == pipeline.S_SELECTED)},
        "tiles": pipeline.tiles([(r["client_status"], r["client_status_round"]) for r in rows], [x["id"] for x in rounds]),
        "candidates": rows,
        "requirements": requirements,
    }


@router.put("/clients/{client_id}/rounds", dependencies=RECRUITER)
def save_client_rounds(client_id: str, body: RoundsIn) -> Dict[str, Any]:
    """Change the client's rounds: rename, reorder, add, and remove (a removed round stays, inactive, with its results)."""
    _client_or_404(client_id)
    names = [" ".join(r.name.split()) for r in body.rounds]
    if any(not n for n in names):
        raise HTTPException(422, "Every round needs a name.")
    if len({n.lower() for n in names}) != len(names):
        raise HTTPException(422, "Two rounds have the same name.")
    if not any(r.active for r in body.rounds):
        raise HTTPException(422, "Keep at least one round.")
    current().store.save_client_rounds(client_id, [{"id": r.id, "name": n, "active": r.active} for r, n in zip(body.rounds, names)])
    current().audit("client.rounds", client_id, {"rounds": [{"name": n, "active": r.active} for r, n in zip(body.rounds, names)]})
    return {"rounds": current().store.client_rounds(client_id)}


@router.put("/invitations/{invitation_id}/journey/{round_id}", dependencies=RECRUITER)
def mark_round(invitation_id: str, round_id: str, body: MarkIn) -> Dict[str, Any]:
    """Set (or, with no result, clear) the result for one candidate at one round of their client's process."""
    inv = INVITES.repo.by_id(invitation_id)
    role = ROLES.get(inv.role_id) if inv else None
    if inv is None or role is None or not role.get("client_id"):
        raise HTTPException(404, "unknown invitation")
    rnd = next((r for r in current().store.client_rounds(role["client_id"]) if r["id"] == round_id), None)
    if rnd is None:
        raise HTTPException(404, "unknown round")
    if body.result is not None and body.result not in pipeline.RESULTS:
        raise HTTPException(422, "unknown result")
    if body.result is not None and not rnd["active"]:
        raise HTTPException(422, "This round was removed from the client's process. Results cannot be added to it.")
    when_at = body.when_at if body.result == pipeline.SCHEDULED else None
    current().store.set_journey_mark(invitation_id, round_id, body.result, when_at)
    current().audit("journey.mark", invitation_id, {"round": rnd["name"], "result": body.result})
    return {"ok": True}


_CANDIDATE_STATUS = {
    "not_invited": "Not invited yet", "invited": "Invited", "no_show": "Did not take the test", "link_opened": "Link opened", "in_test": "Test in progress",
    "not_finished": "Not completed",
    "test_done": "Test completed",
    "test_ended": "Test ended", "interview_scheduled": "Interview scheduled", "in_process": "In process",
    "selected": "Selected", "rejected": "Rejected", "withdrawn": "Withdrawn", "backed_out": "Backed out",
    "another_selected": "Another candidate selected",
}


def _invitation_status(inv: Any, roles_by_id: Dict[str, Any], states: Dict[str, Any], marks: Dict[str, Any], rounds: Dict[str, Any]) -> Tuple[str, Optional[float]]:
    """Where one invitation stands: the status key (see _CANDIDATE_STATUS) and, when an interview is scheduled, when."""
    role = roles_by_id[inv.role_id]
    row = _row(inv, states.get(inv.session_id) if inv.session_id else None, role)
    mine = marks.get(inv.id, {})
    order = [r["id"] for r in rounds.get(role.get("client_id"), [])]
    marked = [(rid, mine[rid]["result"]) for rid in order if rid in mine]
    if marked:
        status, _ = pipeline.client_status(marked)
        if status != pipeline.S_OTHER:
            return status, None
        last = next((rid for rid, res in reversed(marked) if res != pipeline.SKIPPED), None)
        if last is not None and mine[last]["result"] == pipeline.SCHEDULED:
            return "interview_scheduled", mine[last].get("when_at")
        return "in_process", None
    known = {"invited": "invited", "no_show": "no_show", "opened": "link_opened", "completed": "test_done", "ended": "test_ended",
             "incomplete": "not_finished"}.get(row["status"])
    return (known or "in_test"), None  # mcq, interview, coding: the test is running


@router.get("/candidates", dependencies=RECRUITER)
def list_candidates() -> Dict[str, Any]:
    """One entry per candidate (by email), made when the first invitation is sent. The status follows their most recent invitation."""
    roles_by_id = dict(ROLES.items())
    clients = {c["id"]: c["name"] for c in current().store.list_clients()}
    invites = [i for i in INVITES.all() if i.role_id in roles_by_id]
    states = _all_states()
    marks = current().store.journey_marks([i.id for i in invites])
    rounds = {cid: current().store.client_rounds(cid) for cid in {r.get("client_id") for r in roles_by_id.values()} if cid}
    directory = {c["id"]: c for c in current().store.list_candidate_rows()}
    by_email = {c["email"]: c["id"] for c in directory.values()}
    people: Dict[str, List[Any]] = {}  # candidate id -> their invitations, oldest first
    for inv in sorted(invites, key=lambda i: i.created_at):
        cid = inv.candidate_id or by_email.get(inv.candidate_email.strip().lower())
        if cid in directory:
            people.setdefault(cid, []).append(inv)

    out = []
    for cid, c in directory.items():
        mine = people.get(cid, [])
        if not mine:  # added to the list, not invited to anything yet
            out.append({**_candidate_view(c), "clients": [], "roles": [], "status": "not_invited", "status_label": _CANDIDATE_STATUS["not_invited"],
                        "test_at": None, "interview_at": None, "session_id": None, "invited_at": c["created_at"]})
            continue
        latest = mine[-1]
        status, interview_at = _invitation_status(latest, roles_by_id, states, marks, rounds)
        with_session = [i for i in mine if i.session_id]
        out.append({
            **_candidate_view(c),
            "clients": list(dict.fromkeys(clients.get(roles_by_id[i.role_id].get("client_id"), "") for i in mine)),
            "roles": [{"title": roles_by_id[i.role_id]["title"], "client": clients.get(roles_by_id[i.role_id].get("client_id"), "")} for i in mine],
            "status": status, "status_label": _CANDIDATE_STATUS[status], "test_at": latest.slot_start, "interview_at": interview_at,
            "session_id": with_session[-1].session_id if with_session else None, "invited_at": latest.created_at,
        })
    out.sort(key=lambda c: c["invited_at"], reverse=True)
    return {"candidates": out, "statuses": [{"id": k, "label": v} for k, v in _CANDIDATE_STATUS.items()],
            "clients": sorted({n for c in out for n in c["clients"] if n})}


def _role_settings(body: RoleIn) -> Settings:
    try:
        settings = resolve(current().defaults, body.overrides)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not _offered_languages(settings):
        names = ", ".join(language(l).label for l in settings.coding_languages)
        raise HTTPException(422, "This server cannot run any of these languages yet: %s. Connect the code sandbox and install "
                            "at least one runtime (see the README, Code sandbox)." % names)
    return settings


def _skills_without_questions(skills: List[str], level: int) -> List[str]:
    """Skills with no approved question of any type (multiple choice, written, scenario) and no coding problem at this level or one step
    either side: the same rule as the coverage table on the role form, so the warning never contradicts the table."""
    problems = current().store.coding_problems()
    return [s for s in coverage_gaps(skills, current().store.questions(), level, types=QUESTION_TYPES)
            if not any(p.skill == s and abs(p.level - level) <= 1 for p in problems)]


def _role_checks(role_id: str, body: RoleIn, settings: Settings) -> Dict[str, Any]:
    coding_available = (len(select_problems(body.skills, settings.coding_task_count, current().store.coding_problems(), body.level, secondary=body.secondary_skills))
                        if tuple(settings.coding_languages) != ("javascript",) else None)
    return {"id": role_id, "title": body.title, "level": body.level, "settings": asdict(settings),
            "coding_available": coding_available, "coding_needed": settings.coding_task_count,
            "coverage_gaps": _skills_without_questions(body.skills + body.secondary_skills, body.level)}  # warning only, never blocks an invite (F09)


MAX_CANDIDATE_SKILLS = 30  # technologies kept per candidate or invitation (for the reviewer)


def _clean_skills(skills: List[str]) -> List[str]:
    out: List[str] = []
    for raw in skills:
        t = str(raw).strip().lower()
        if t and len(t) <= 40 and t not in out:
            out.append(t)
    return out[:30]


def _clean_role_fields(body: RoleIn) -> None:
    """Tidy the title, skills and requirement number. At least one primary skill is required."""
    body.title, body.client_req_number = " ".join(body.title.split()), body.client_req_number.strip()
    if not body.title:
        raise HTTPException(422, "Enter a role title.")
    if len(body.job_description.strip()) < 20:
        raise HTTPException(422, "Enter the job description, at least 20 characters (spaces do not count).")
    body.skills = _clean_skills(body.skills)
    body.secondary_skills = [x for x in _clean_skills(body.secondary_skills) if x not in body.skills]
    if not body.skills:
        raise HTTPException(422, "Add at least one primary skill.")


def _req_key(value: str) -> str:
    """Requirement numbers are compared ignoring case and extra spaces: 'REQ-1' and 'req-1 ' are the same number."""
    return " ".join(str(value or "").split()).casefold()


def _client_req_numbers(client_id: str, exclude_role: Optional[str] = None) -> List[Dict[str, str]]:
    rows = [{"number": str(r.get("client_req_number") or "").strip(), "role_id": rid, "title": r.get("title", ""), "status": r.get("status") or "open"}
            for rid, r in ROLES.items() if r.get("client_id") == client_id and rid != exclude_role and str(r.get("client_req_number") or "").strip()]
    return sorted(rows, key=lambda x: x["number"].casefold())


def _check_requirement_unique(client_id: str, number: str, exclude_role: Optional[str] = None) -> None:
    """One client's requirement number is used by one role only. An empty number is allowed any number of times."""
    if not _req_key(number):
        return
    for row in _client_req_numbers(client_id, exclude_role):
        if _req_key(row["number"]) == _req_key(number):
            raise HTTPException(409, "Requirement number %s is already used for this client, by the role \"%s\". Use a different number." % (row["number"], row["title"]))


@router.get("/clients/{client_id}/requirement-numbers", dependencies=RECRUITER)
def client_requirement_numbers(client_id: str, exclude_role: str = "") -> Dict[str, Any]:
    """The requirement numbers already used by this client's roles, so the role form can warn before saving."""
    return {"numbers": _client_req_numbers(client_id, exclude_role or None)}


@router.post("/roles", dependencies=RECRUITER)
def create_role(body: RoleIn) -> Dict[str, Any]:
    settings = _role_settings(body)
    _clean_role_fields(body)
    _role_client(body.client_id)
    _check_requirement_unique(body.client_id, body.client_req_number)
    role_id = uuid.uuid4().hex
    ROLES[role_id] = {"id": role_id, "title": body.title, "skills": body.skills, "secondary_skills": body.secondary_skills,
                      "client_id": body.client_id, "client_req_number": body.client_req_number, "status": body.status, "notes": body.notes,
                      "job_description": body.job_description.strip(), "level": body.level, "cluster": body.cluster.strip().lower(), "settings": settings,
                      "overrides": dict(body.overrides or {})}  # what the role set itself: the rest follows the platform defaults
    current().audit("role.create", role_id, {"title": body.title})
    return _role_checks(role_id, body, settings)


def _role_view(role: Dict[str, Any], invited: int) -> Dict[str, Any]:
    cfg: Settings = role["settings"]
    client = current().store.get_client(role["client_id"]) if role.get("client_id") else None
    return {"id": role["id"], "title": role["title"], "skills": list(role["skills"]), "level": role.get("level", 2),
            "secondary_skills": list(role.get("secondary_skills", [])), "client_id": role.get("client_id"),
            "client_name": client["name"] if client else "", "client_req_number": role.get("client_req_number", ""),
            "status": role.get("status", "open"),
            "cluster": role.get("cluster", ""), "notes": role.get("notes", ""), "created_at": role.get("created_at"),
            "has_job_description": bool((role.get("job_description") or "").strip()),
            "coding_languages": list(cfg.coding_languages), "invited": invited}


@router.get("/roles", dependencies=RECRUITER)
def list_roles() -> Dict[str, Any]:
    """Every role, newest first, with how many candidates were invited to it."""
    invited = Counter(i.role_id for i in INVITES.all())
    roles = [_role_view(r, invited.get(rid, 0)) for rid, r in ROLES.items()]
    roles.sort(key=lambda r: r["created_at"] or 0, reverse=True)
    return {"roles": roles}


@router.get("/roles/{role_id}", dependencies=RECRUITER)
def get_role(role_id: str) -> Dict[str, Any]:
    role = ROLES.get(role_id)
    if role is None:
        raise HTTPException(404, "unknown role")
    return {**_role_view(role, sum(1 for i in INVITES.all() if i.role_id == role_id)), "job_description": role.get("job_description", "")}


@router.put("/roles/{role_id}", dependencies=RECRUITER)
def update_role(role_id: str, body: RoleIn) -> Dict[str, Any]:
    """Edit a role. It applies to candidates who have not started yet; a session that began keeps its settings."""
    role = ROLES.get(role_id)
    if role is None:
        raise HTTPException(404, "unknown role")
    settings = _role_settings(body)
    _clean_role_fields(body)
    _role_client(body.client_id, keep=role.get("client_id"))
    if body.client_id != role.get("client_id") or _req_key(body.client_req_number) != _req_key(role.get("client_req_number", "")):
        _check_requirement_unique(body.client_id, body.client_req_number, exclude_role=role_id)  # only when the number or client changes
    current().store.update_role(role_id, {"title": body.title, "skills": body.skills, "secondary_skills": body.secondary_skills,
                                          "client_id": body.client_id, "client_req_number": body.client_req_number,
                                          "status": body.status, "notes": body.notes, "level": body.level,
                                          "job_description": body.job_description.strip(),
                                          "cluster": body.cluster.strip().lower(), "settings": settings, "overrides": dict(body.overrides or {})})
    current().audit("role.update", role_id, {"title": body.title})
    return _role_checks(role_id, body, settings)


@router.post("/roles/{role_id}/invitations", dependencies=RECRUITER)
def create_invitation(role_id: str, body: InviteIn) -> Dict[str, Any]:
    role = ROLES.get(role_id)
    if role is None:
        raise HTTPException(404, "unknown role")
    _refuse_closed_or_inactive(role)
    if body.interview_mode == "adaptive":
        if current().writer is None:
            raise HTTPException(422, "Adaptive mode needs the AI question writer, which is not set up on this server (Amazon Bedrock).")
        if not (role.get("job_description") or "").strip():
            raise HTTPException(422, "This role has no job description. Edit the role and add one to use adaptive mode.")
    is_open = body.link_mode == "open"
    if not is_open and body.slot_start is None:
        raise HTTPException(422, "Choose a date and time for the test.")
    if not is_open and not current().config.allow_past_slots and _ts(body.slot_start) < time.time() - current().defaults.join_late_seconds:
        raise HTTPException(422, "That time has already passed. Choose a time from now on, or send a 24-hour link.")
    cand, created = _candidate_for_invite(body, role_id)
    try:
        inv, token = INVITES.create(role_id, ("%s %s" % (cand["first_name"], cand["last_name"])).strip(), cand["email"], _ts(body.slot_start) if body.slot_start else 0.0,
                                    _ts(body.expires_at) if body.expires_at and not is_open else None, body.extra_time_pct,
                                    _clean_skills(body.skills)[:MAX_CANDIDATE_SKILLS] or list(cand.get("skills") or []),  # the resume technologies kept with the candidate, unless this invitation gives its own
                                    body.interview_mode, open_link=is_open, candidate_id=cand["id"])
    except ValueError as exc:
        if created:  # the person was added only for this invitation: do not keep their details when it failed
            current().store.delete_candidate_if_unreferenced(cand["id"])
        raise HTTPException(422, str(exc))
    current().audit("invitation.create", inv.id, {"role": role_id, "link": body.link_mode})  # ids only: the audit log must hold no candidate details
    return _deliver_invitation(inv, role, token, datetime.fromtimestamp(inv.slot_start, tz=timezone.utc), body.send_email, rescheduled=False)


def _refuse_closed_or_inactive(role: Dict[str, Any]) -> None:
    """No new invitations for a requirement that is closed, or for a client that is no longer active."""
    if (role.get("status") or "open") == "closed":
        raise HTTPException(409, "This requirement is closed, so no new invitations can be sent. Reopen it first (Edit role, Requirement status).")
    client = current().store.get_client(role["client_id"]) if role.get("client_id") else None
    if client is not None and client["status"] != "active":
        raise HTTPException(409, "%s is inactive, so no new invitations can be sent for its requirements. Make the client active first." % client["name"])


def _candidate_for_invite(body: InviteIn, role_id: str) -> Tuple[Dict[str, Any], bool]:
    """The candidate record for an invitation, and whether it was made just now: the one chosen, or the one that owns the email, or a
    new one (BR-11). The same person cannot be on the same requirement twice, whichever way they were found."""
    store = current().store
    if body.candidate_id:
        cand = store.get_candidate(body.candidate_id)
        if cand is None:
            raise HTTPException(404, "unknown candidate")
        if _on_requirement(cand["id"], role_id):
            raise HTTPException(409, "%s is already on this requirement. To send a new link, use Resend invite on the dashboard." % _candidate_view(cand)["name"])
        return cand, False
    email = body.candidate_email.strip().lower()
    if not body.candidate_name.strip():
        raise HTTPException(422, "Choose a candidate, or give a name and an email.")
    if not is_valid_email(email):
        raise HTTPException(422, "Enter a valid email address, like name@company.com.")
    cand = store.candidate_by_email(email)
    if cand is not None and _on_requirement(cand["id"], role_id):
        raise HTTPException(409, "%s is already on this requirement. To send a new link, use Resend invite on the dashboard." % _candidate_view(cand)["name"])
    if cand is None:  # an invitation made by name and email (the old way) still makes the record; the contact number can be added later
        first, _, last = " ".join(body.candidate_name.split()).partition(" ")
        return store.add_candidate(first, last, email, ""), True
    return cand, False


def _deliver_invitation(inv: Any, role: Dict[str, Any], token: str, slot: datetime, send_email: bool, rescheduled: bool) -> Dict[str, Any]:
    """The link and calendar file for the recruiter, and the email to the candidate when email is set up (a failed or switched-off
    email never blocks an invitation: the recruiter can share the link by hand)."""
    ctx = current()
    link = "%s%s/candidate/%s" % (ctx.config.frontend_url, "/demo" if ctx.demo else "", token)
    ics = "" if inv.open_link else build_ics(inv.id, "Candidate screening: %s" % role["title"],  # a 24-hour link has no slot to put in a calendar
                    "Your technical screening, %s. Join with this personal link: %s" % (slot_text(inv.slot_start), link), slot, duration_minutes=60)
    email = {"enabled": bool(ctx.mailer and ctx.mailer.enabled), "sent": False, "error": None}
    if email["enabled"] and send_email:
        try:
            subject, text, html = invitation_message(inv.candidate_name, role["title"], inv.slot_start, link,
                                                     int(ctx.defaults.join_early_seconds // 60), int(ctx.defaults.join_late_seconds // 60), rescheduled,
                                                     open_until=inv.expires_at if inv.open_link else None)
            ctx.mailer.send(inv.candidate_email, subject, text, html, ics or None)
            email["sent"] = True
            ctx.invites.mark_sent(inv.id)  # the dashboard shows when the invitation was sent
            ctx.audit("invitation.email", inv.id)
        except Exception as exc:  # the recruiter sees the reason and shares the link by hand
            email["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
            logging.getLogger("screenkit").warning("invitation email for %s failed (%s)", inv.id, type(exc).__name__)
    return {"invitation_id": inv.id, "token": token, "link": link, "ics": ics, "email": email}


class RescheduleIn(BaseModel):
    link_mode: str = Field(default="scheduled", pattern="^(scheduled|open)$")  # a new date and time, or a new 24-hour test link
    slot_start: Optional[datetime] = None  # required for a scheduled invitation
    send_email: bool = True


@router.post("/invitations/{invitation_id}/reschedule", dependencies=RECRUITER)
def reschedule_invitation(invitation_id: str, body: RescheduleIn) -> Dict[str, Any]:
    """Send a candidate who did not join a new link for a new date and time. The old link stops working. Only for an invitation
    nobody has used: a candidate who joined is followed up in their session instead."""
    inv = current().invites.repo.by_id(invitation_id)
    if inv is None:
        raise HTTPException(404, "unknown invitation")
    role = ROLES.get(inv.role_id)
    if role is None:
        raise HTTPException(404, "unknown role")
    is_open = body.link_mode == "open"
    if not is_open and body.slot_start is None:
        raise HTTPException(422, "Choose a date and time for the test.")
    try:
        token = INVITES.reschedule(invitation_id, _ts(body.slot_start) if body.slot_start else None, open_link=is_open)
    except InviteError as exc:
        raise HTTPException(409, "This candidate has already joined, so the invitation cannot be moved." if exc.reason == "already_used" else "unknown invitation")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    current().audit("invitation.reschedule", invitation_id)
    fresh = INVITES.repo.by_id(invitation_id)
    return _deliver_invitation(fresh, role, token, datetime.fromtimestamp(fresh.slot_start, tz=timezone.utc), body.send_email, rescheduled=True)


# ---------------------------------------------------------------------------------------------
# Candidates: one record per email, with a resume kept privately (CA-01 to CA-06)
# ---------------------------------------------------------------------------------------------
MAX_RESUME_BYTES = 5 * 1024 * 1024
_RESUME_TYPES = {".pdf": "application/pdf", ".doc": "application/msword",
                 ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


class CandidateIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=320)
    phone: str = Field(min_length=1, max_length=30)
    skills: Optional[List[str]] = Field(default=None, max_length=30)  # technologies read from the resume; None leaves them as they are


def _candidate_fields(body: CandidateIn) -> Tuple[str, str, str, str]:
    first, last = " ".join(body.first_name.split()), " ".join(body.last_name.split())
    email, phone = body.email.strip().lower(), " ".join(body.phone.split())
    if not first or not last:
        raise HTTPException(422, "Enter the first name and the last name.")
    if not is_valid_email(email):
        raise HTTPException(422, "Enter a valid email address, like name@company.com.")
    digits = phone[1:] if phone.startswith("+") else phone
    if not re.fullmatch(r"[0-9 ]+", digits or "x") or not 7 <= len(digits.replace(" ", "")) <= 15:
        raise HTTPException(422, "Enter a contact number with 7 to 15 digits. A leading + and spaces are fine.")
    return first, last, email, phone


def _candidate_view(c: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": c["id"], "first_name": c["first_name"], "last_name": c["last_name"], "name": ("%s %s" % (c["first_name"], c["last_name"])).strip(),
            "email": c["email"], "phone": c["phone"], "skills": list(c.get("skills") or []), "resume": {"name": c["resume_name"]} if c.get("resume_key") else None}


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _on_requirement(candidate_id: str, role_id: Optional[str]) -> bool:
    return bool(role_id) and any(i.candidate_id == candidate_id and i.role_id == role_id for i in INVITES.all())


@router.get("/candidates/lookup", dependencies=RECRUITER)
def lookup_candidate(email: str, role_id: Optional[str] = None) -> Dict[str, Any]:
    """Who owns this email? Used while typing, so the recruiter reuses the person instead of making a second record (BR-11)."""
    c = current().store.candidate_by_email(email) if is_valid_email(email) else None
    return {"candidate": _candidate_view(c) if c else None, "on_requirement": bool(c) and _on_requirement(c["id"], role_id)}


@router.get("/candidates/search", dependencies=RECRUITER)
def search_candidates(q: str = "", role_id: Optional[str] = None) -> Dict[str, Any]:
    """Find a candidate by first name, last name, email or contact number (case and spaces ignored). Candidates already on
    `role_id` are included and marked (`on_requirement`) with where they stand, so the recruiter sees why they cannot be invited again."""
    term = " ".join(q.lower().split())
    if len(term) < 2:
        return {"candidates": []}
    number = _digits(term) if re.fullmatch(r"[+0-9 ]+", term) else ""
    on_role = {i.candidate_id: i for i in sorted(INVITES.all(), key=lambda i: i.created_at) if role_id and i.role_id == role_id and i.candidate_id}  # the latest per candidate
    found = []
    for c in current().store.list_candidate_rows():
        hay = [c["first_name"].lower(), c["last_name"].lower(), ("%s %s" % (c["first_name"], c["last_name"])).lower().strip(), c["email"]]
        if any(term in h for h in hay) or (number and len(number) >= 3 and number in _digits(c["phone"])):
            found.append(c)
    found.sort(key=lambda c: (c["first_name"].lower(), c["last_name"].lower()))
    shown = found[:20]
    here = {c["id"] for c in shown if c["id"] in on_role}
    where: Dict[str, Dict[str, Any]] = {}
    if here:
        roles_by_id = dict(ROLES.items())
        states = _all_states()
        invs = [on_role[cid] for cid in here]
        marks = current().store.journey_marks([i.id for i in invs])
        rounds = {cid: current().store.client_rounds(cid) for cid in {r.get("client_id") for r in roles_by_id.values()} if cid}
        for cid in here:
            inv = on_role[cid]
            status, _ = _invitation_status(inv, roles_by_id, states, marks, rounds)
            where[cid] = {"on_requirement": True, "requirement_status": status, "requirement_status_label": _CANDIDATE_STATUS[status],
                          "invited_at": inv.created_at, "test_at": None if inv.open_link else inv.slot_start, "open_link": inv.open_link}
    return {"candidates": [{**_candidate_view(c), **where.get(c["id"], {"on_requirement": False})} for c in shown]}


@router.post("/candidates", dependencies=RECRUITER)
def create_candidate(body: CandidateIn) -> Dict[str, Any]:
    first, last, email, phone = _candidate_fields(body)
    existing = current().store.candidate_by_email(email)
    if existing is not None:  # BR-11: never a second record for an email
        raise HTTPException(409, {"reason": "email_exists", "message": "This email already belongs to %s." % _candidate_view(existing)["name"],
                                  "candidate": _candidate_view(existing)})
    c = current().store.add_candidate(first, last, email, phone, _clean_skills(body.skills or [])[:MAX_CANDIDATE_SKILLS])
    current().audit("candidate.create", c["id"])  # the id only: the audit log holds no personal details
    return _candidate_view(c)


@router.put("/candidates/{candidate_id}", dependencies=RECRUITER)
def update_candidate(candidate_id: str, body: CandidateIn) -> Dict[str, Any]:
    """Correct a candidate's details. A new email must not belong to someone else; when it changes, the links nobody has used
    stop working and new ones are needed (BR-21). The change applies to every requirement the candidate is on."""
    store = current().store
    old = store.get_candidate(candidate_id)
    if old is None:
        raise HTTPException(404, "unknown candidate")
    first, last, email, phone = _candidate_fields(body)
    other = store.candidate_by_email(email)
    if other is not None and other["id"] != candidate_id:
        raise HTTPException(409, {"reason": "email_exists", "message": "This email already belongs to %s." % _candidate_view(other)["name"], "candidate": _candidate_view(other)})
    store.update_candidate(candidate_id, first, last, email, phone, None if body.skills is None else _clean_skills(body.skills)[:MAX_CANDIDATE_SKILLS])
    email_changed = email != old["email"]
    revoked = INVITES.repo.rename_and_revoke(candidate_id, ("%s %s" % (first, last)).strip(), email, revoke=email_changed)
    changed = [n for n, a, b in (("first_name", old["first_name"], first), ("last_name", old["last_name"], last), ("email", old["email"], email), ("phone", old["phone"], phone)) if a != b]
    current().audit("candidate.update", candidate_id, {"changed": changed, "links_revoked": revoked})  # which fields, never the values
    return {**_candidate_view(store.get_candidate(candidate_id)), "links_revoked": revoked}


def _resume_kind(name: str, data: bytes) -> str:
    """The extension to store under, after checking that the bytes really are a PDF, DOC or DOCX (the file name alone proves nothing)."""
    ext = os.path.splitext(name.lower())[1]
    if ext not in _RESUME_TYPES:
        raise HTTPException(422, "Only PDF, DOC or DOCX files are accepted.")
    if ext == ".pdf" and data[:5] != b"%PDF-":
        raise HTTPException(422, "This file is not a real PDF.")
    if ext == ".doc" and data[:8] != bytes.fromhex("D0CF11E0A1B11AE1"):
        raise HTTPException(422, "This file is not a real DOC file.")
    if ext == ".docx":
        try:
            ok = data[:2] == b"PK" and "word/document.xml" in zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            ok = False
        if not ok:
            raise HTTPException(422, "This file is not a real DOCX file.")
    return ext


@router.post("/candidates/{candidate_id}/resume", dependencies=RECRUITER)
async def upload_resume(candidate_id: str, request: Request, filename: str = "resume.pdf") -> Dict[str, Any]:
    """Keep a resume with the candidate (the raw file as the request body). PDF, DOC or DOCX, up to 5 MB, stored privately."""
    try:
        data = await _read_capped(request, MAX_RESUME_BYTES, "resume")
    except HTTPException as exc:
        raise HTTPException(exc.status_code, "The file is larger than 5 MB." if exc.status_code == 413 else "The file is empty.")
    return await run_in_threadpool(_store_resume, candidate_id, filename, data)


def _store_resume(candidate_id: str, filename: str, data: bytes) -> Dict[str, Any]:
    ctx = current()
    cand = ctx.store.get_candidate(candidate_id)
    if cand is None:
        raise HTTPException(404, "unknown candidate")
    name = re.sub(r"[\x00-\x1f\x7f]", "", os.path.basename(filename.replace("\\", "/")))[:255] or "resume"
    ext = _resume_kind(name, data)
    key = "%s_resume%s" % (candidate_id, ext)
    ctx.media.put(key, data)
    if cand.get("resume_key") and cand["resume_key"] != key:
        ctx.media.delete(cand["resume_key"])  # replaced by a file of another type
    ctx.store.set_candidate_resume(candidate_id, name, key)
    ctx.audit("candidate.resume", candidate_id, {"action": "upload", "bytes": len(data)})  # no file name or content
    return _candidate_view(ctx.store.get_candidate(candidate_id))


@router.delete("/candidates/{candidate_id}/resume", dependencies=RECRUITER)
def remove_resume(candidate_id: str) -> Dict[str, Any]:
    ctx = current()
    cand = ctx.store.get_candidate(candidate_id)
    if cand is None:
        raise HTTPException(404, "unknown candidate")
    if cand.get("resume_key"):
        ctx.media.delete(cand["resume_key"])
    ctx.store.set_candidate_resume(candidate_id, None, None)
    ctx.audit("candidate.resume", candidate_id, {"action": "remove"})
    return _candidate_view(ctx.store.get_candidate(candidate_id))


@router.get("/candidates/{candidate_id}/resume", dependencies=RECRUITER)
def download_resume(candidate_id: str) -> Response:
    """Only signed-in recruiters and admins can open it. It is never a public address."""
    cand = current().store.get_candidate(candidate_id)
    if cand is None or not cand.get("resume_key"):
        raise HTTPException(404, "no resume")
    ext = os.path.splitext(cand["resume_key"])[1]
    current().audit("candidate.resume", candidate_id, {"action": "open"})
    return _media_response(cand["resume_key"], _RESUME_TYPES.get(ext, "application/octet-stream"), "no resume")


@router.post("/resume/parse", dependencies=RECRUITER)
async def resume_parse(request: Request) -> Dict[str, Any]:
    """Read a resume (the raw file as the request body) and return the name, email, phone and skills it seems to hold.
    Nothing is stored: the recruiter checks the result and then sends the invitation."""
    data = await _read_capped(request, MAX_RESUME_BYTES, "resume", allow_empty=True)  # capped as it arrives, like the resume upload; empty gets the plain answer below
    return await run_in_threadpool(_read_resume, data, request)


def _read_resume(data: bytes, request: Request) -> Dict[str, Any]:
    ctx = current()
    if ctx.demo:
        _limit_heavy(request)
    try:
        text = extract_text(data)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception:  # a damaged file: say so without leaking parser details
        raise HTTPException(422, "The file could not be read. Try a PDF, Word (.docx) or text file.")
    skills = sorted({q.skill for q in ctx.store.questions()} - {"general"})  # approved questions only: the skills a candidate can be asked about
    ctx.audit("resume.parse", None)  # no file name, no content
    return parse_resume(text, skills)


def _offered_languages(cfg: Settings) -> List[str]:
    """The languages the candidate can choose from: the role's languages that the code sandbox has installed."""
    supports = getattr(current().runner, "supports", None)
    return [l for l in cfg.coding_languages if supports is None or supports(l)]


def _make_session(inv: Any) -> Any:
    """Create the candidate's session from the role, in the interview mode chosen when they were invited.

    Question bank mode: random questions from the bank at the role's level and about the role's skills (not the candidate's own).
    Adaptive mode: the questions are written by the AI from the role, its job description and the hiring manager's notes."""
    role = ROLES[inv.role_id]
    ctx = current()
    # A setting the Admin screen can change follows the platform default, unless this role set its own value.
    settings: Settings = replace(role["settings"], **{k: getattr(ctx.defaults, k) for k in ADMIN_KEYS if k not in (role.get("overrides") or {})})
    level = role.get("level") or 2
    skills = list(role["skills"])  # the role decides what is asked, not what the candidate listed on their resume
    secondary = list(role.get("secondary_skills", []))  # about 30% of the questions; the primary skills give the other 70%
    mcq = None
    flow = None
    total = None
    if inv.interview_mode == "adaptive":
        job_description = (role.get("job_description") or "").strip()
        if ctx.writer is None or not job_description:
            raise HTTPException(409, {"reason": "adaptive_unavailable", "detail": "This interview cannot be prepared. Ask your recruiter."})
        brief = RoleBrief(role["title"], level, tuple(skills), job_description, role.get("notes", ""), tuple(secondary), settings.scenario_count)
        try:
            knowledge = ctx.writer.knowledge_round(brief, settings.mcq_count, settings.theory_count) if settings.mcq_count + settings.theory_count else []
            first, decision = ctx.writer.first_scenario(brief)
        except AdaptiveError:
            raise HTTPException(503, {"reason": "questions_unavailable", "detail": "We could not prepare your questions just now. Please try the link again in a minute."})
        flow = AdaptiveFlow(ctx.writer, brief, [decision])
        questions, total = [first], settings.scenario_count
    else:
        bank_now = ctx.store.questions()
        rng = random.Random(secrets.randbits(64))  # a fresh draw for each candidate, so candidates for one role get different questions
        # Round 1: knowledge questions, multiple choice and typed theory. Round 2: scenario questions answered by voice.
        mcq_qs = select_questions(skills, settings.mcq_count, bank_now, level, ("mcq",), rng=rng, secondary=secondary) if settings.mcq_count else []
        theory_qs = (select_questions(skills, settings.theory_count, bank_now, level, ("theory",), [q.id for q in mcq_qs], rng=rng, secondary=secondary)
                     if settings.theory_count else [])
        knowledge = mcq_qs + theory_qs
        shortage = settings.mcq_count + settings.theory_count - len(knowledge)
        if shortage > 0:  # the bank has too few of one type: fill with the other so the round keeps its length
            knowledge += select_questions(skills, shortage, bank_now, level, KNOWLEDGE_TYPES, [q.id for q in knowledge], rng=rng, secondary=secondary)
        questions = select_questions(skills, settings.scenario_count, bank_now, level, ("scenario",), rng=rng, secondary=secondary)
        if not questions:
            raise HTTPException(409, {"reason": "no_questions", "detail": "No approved questions match this role yet. Ask your recruiter."})
    if knowledge:
        mcq = McqRound(knowledge, inv.session_id, settings.mcq_seconds, settings.mcq_warning_seconds, inv.extra_time_pct)
    interview_settings = replace(settings, answer_window_seconds=settings.scenario_window_seconds)
    if tuple(settings.coding_languages) != ("javascript",):
        if len(select_problems(skills, settings.coding_task_count, ctx.store.coding_problems(), level, secondary=secondary)) < settings.coding_task_count:
            raise HTTPException(409, {"reason": "no_questions", "detail": "There are not enough approved coding questions for this role yet. Ask your recruiter."})
    state = {
        "role_id": inv.role_id,
        "invitation_id": inv.id,
        "candidate_name": inv.candidate_name,
        "candidate_email": inv.candidate_email,
        "settings": settings,
        "extra_time_pct": inv.extra_time_pct,
        "monitor": IntegrityMonitor(settings),
        "interview": Interview(questions, interview_settings, inv.extra_time_pct, mode=inv.interview_mode, flow=flow, total=total),
        "started_at": time.time(),
    }
    if mcq is not None:
        state["mcq"] = mcq
    SESSIONS[inv.session_id] = state
    return role, settings


def _rounds(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The plan shown to the candidate: what comes in which order and how long each part is."""
    cfg: Settings = s["settings"]
    iv: Interview = s["interview"]
    rounds = []
    if s.get("mcq") is not None:
        rounds.append({"id": "mcq", "title": "Knowledge questions", "count": len(s["mcq"].questions), "minutes": round(cfg.mcq_seconds / 60),
                       "mcq": s["mcq"].mcq_total, "theory": s["mcq"].theory_total})
    rounds.append({"id": "scenario", "title": "Scenario questions", "count": iv.total_questions, "adaptive": iv.mode == "adaptive",
                   "minutes": round(iv.total_questions * cfg.scenario_window_seconds / 60)})
    offered = _offered_languages(cfg)
    rounds.append({"id": "coding", "title": "Coding", "count": cfg.coding_task_count, "pick": cfg.coding_pick,
                   "minutes": round(cfg.coding_round_seconds / 60),
                   "choose_language": len(offered) > 1 and tuple(cfg.coding_languages) != ("javascript",)})
    return rounds


def _test_not_started(session_id: str) -> bool:
    """True while the candidate has only opened the link: no round has begun and the session has not ended. A link in this state can be
    opened again (the same session carries on); once any round has started it is closed, because the test is timed and single-attempt."""
    s = SESSIONS.get(session_id)
    if s is None or s["monitor"].ended:
        return False
    mcq = s.get("mcq")
    return not ((mcq is not None and mcq.started_at is not None) or s["interview"].phase is not Phase.NOT_STARTED or s.get("coding") is not None)


@router.post("/candidate/redeem")
def redeem(body: RedeemIn) -> Dict[str, Any]:
    try:
        inv = INVITES.redeem(body.token, resume_if=_test_not_started)
    except InviteError as exc:
        status = {"invalid": 404, "already_used": 410, "expired": 410, "too_early": 403}.get(exc.reason, 400)
        raise HTTPException(status, {"reason": exc.reason, "detail": exc.detail, **exc.extra})
    if inv.resumed:  # opened before and not started: the same session, nothing new to create
        role, settings = ROLES[inv.role_id], SESSIONS.get(inv.session_id)["settings"]
        current().audit("candidate.link_reopened", inv.id, {})
    else:
        try:
            role, settings = _make_session(inv)
            # Save the new session now: if that fails the link is given back below. This relies on UnitOfWork.commit() emptying `_new`, so the
            # commit the middleware does at the end of the request finds nothing to insert (tested: one session per link, see test_redeem_saves_once).
            uow().commit()
        except Exception:
            INVITES.release(inv.id)
            raise
    sess = SESSIONS.get(inv.session_id)
    rounds = _rounds(sess)
    return {
        "session_id": inv.session_id,
        "role_title": role["title"],
        "candidate_name": inv.candidate_name,
        "answer_window_seconds": sess["interview"].settings.answer_window_seconds,
        "warning_seconds": settings.warning_seconds,
        "question_count": sess["interview"].total_questions,
        "rounds": rounds,
        "total_minutes": sum(r["minutes"] for r in rounds),
        "camera_required": settings.camera_required,
        "extra_time_pct": inv.extra_time_pct,
        "face_match": current().face_match is not None,  # the setup check asks for consent and a reference photo
        "face_check_seconds": _face_check_seconds(),
        "tab_away_seconds": settings.tab_away_seconds,  # the browser's timer for time away from the test window
        "looking_away_min_seconds": settings.looking_away_min_seconds,  # the shortest look away the camera check reports
    }


def _consent_view(s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The saved consent for the reviewer, with how long it is kept (the candidate record's retention; None means no limit)."""
    record = s.get("consent")
    if not record:
        return None
    days = current().config.record_retention_days
    return {**record, "kept_days": days if days > 0 else None}


def _face_check_seconds() -> int:
    from .face_check import check_seconds
    return check_seconds()


def _turn_view(t: Optional[Turn]) -> Optional[Dict[str, Any]]:
    if t is None:
        return None
    return {"index": t.index, "text": t.text}


def _merge_heard(server: Optional[str], browser: Optional[str]) -> str:
    """Join two pieces of one answer that the server heard on two separate listening connections (before and after a page refresh), so
    neither is thrown away. If one contains the other, the longer one is kept. Not used to mix the server's words with the browser's own
    recognition: those are the same speech worded differently, and the server's words win there."""
    a, b = (server or "").strip(), (browser or "").strip()
    if not b or b in a:
        return a
    if not a or a in b:
        return b
    return a + " " + b


def _finalize_overdue(s: Dict[str, Any], session_id: Optional[str]) -> None:
    """An answer window that closed while the browser was away (a refresh, a closed tab) is saved here, with the words the server heard
    on the listening connection, instead of leaving the candidate stuck on 'Saving your answer'."""
    iv: Interview = s["interview"]
    ctx = current()
    now = time.time()
    if session_id is None or not iv.overdue(now) or any(k[0] == session_id for k in list(ctx.listening)):
        return
    index = iv.current.index if iv.current is not None else -1
    heard = ctx.live_transcripts.pop((session_id, index), "") or ""
    iv.finalize_late(now, heard, "whisper")
    if ctx.transcriber is not None and index >= 0 and iv.turns[index].no_response and ctx.media.exists("%s_%d.webm" % (session_id, index)):
        ctx.transcriber.enqueue(session_id, index)  # nothing was heard live, but a recording exists: let Amazon Transcribe try
    current().audit("interview.answer_saved_late", session_id, {"turn": index, "words": len(heard.split())})


def _interview_state(s: Dict[str, Any], events: Optional[List[str]] = None, session_id: Optional[str] = None) -> Dict[str, Any]:
    iv: Interview = s["interview"]
    now = time.time()
    events = (events or []) + iv.tick(now)
    _finalize_overdue(s, session_id)
    window = None
    if iv.window is not None:
        w = iv.window
        window = {"state": w.state.value, "remaining": w.remaining(now), "duration": w.duration,
                  "deadline": now + w.remaining(now), "server_time": now, "accepts_audio": w.accepts_audio(now)}
    return {"phase": iv.phase.value, "turn": _turn_view(iv.current), "question_number": iv.question_number,
            "total_questions": iv.total_questions, "window": window, "events": events,
            "session_ended": s["monitor"].ended, "voice": current().voice is not None,
            "voice_pipeline": "open" if (current().speech is not None and current().listen is not None) else "browser"}


# ---------------------------------------------------------------------------------------------
# Multiple-choice round
# ---------------------------------------------------------------------------------------------
class McqAnswerIn(BaseModel):
    question_id: str = Field(max_length=60)
    choices: List[int] = Field(default=[], max_length=8)  # positions in the list the candidate was shown (multiple choice)
    text: Optional[str] = Field(default=None, max_length=4000)  # the typed answer (theory questions)


def _mcq(s: Dict[str, Any]) -> McqRound:
    m = s.get("mcq")
    if m is None:
        raise HTTPException(404, "this test has no multiple-choice round")
    return m


def _mcq_state(s: Dict[str, Any]) -> Dict[str, Any]:
    m = _mcq(s)
    now = time.time()
    events = m.tick(now)
    w = m.window
    state: Dict[str, Any] = {
        "started": m.started_at is not None, "submitted": m.done, "session_ended": s["monitor"].ended,
        "total": len(m.questions), "answered": m.answered, "mcq_total": m.mcq_total, "theory_total": m.theory_total, "events": events,
        "window": {"state": w.state.value, "remaining": w.remaining(now), "duration": w.duration, "deadline": now + w.remaining(now),
                   "server_time": now, "warning_seconds": w.warning_seconds},
    }
    if m.started_at is not None and not m.done:
        state["questions"] = m.candidate_view(now)  # never contains the correct answers
    return state


def _refuse_if_ended(s: Dict[str, Any]) -> None:
    """A session that was ended (too many tab switches, too long away from the test window) takes nothing more: no answers, no uploads, no
    code. Checked here on the server, because the page stopping is not enough. Only a reviewer can reinstate it, and then this passes again.
    Integrity events themselves are still recorded, so the reviewer sees what happened after the end."""
    if s["monitor"].ended:
        raise HTTPException(409, {"reason": "session_ended", "detail": "This session has ended, so nothing more can be saved."})


def _require_consent(s: Dict[str, Any]) -> None:
    """The candidate must have agreed to the current consent text before the test starts or anything is recorded. Checked here on the
    server: the welcome page asks for it, but the server cannot rely on the page. A session whose first round has already begun is left
    alone, so a candidate who started before this rule existed is not cut off in the middle."""
    if session_status(s) != "opened":
        return
    record = s.get("consent")
    if not record or record.get("version") != consent_text.CONSENT_VERSION:
        raise HTTPException(409, {"reason": "consent_required",
                                  "detail": "Agree to the consent text on the welcome page before the test starts or anything is recorded."})


def _require_setup_photo(session_id: str) -> None:
    """With the same-person check switched on, the photo taken at the setup check is required before the first round starts. The page
    does not let a candidate go on without it; this makes the server refuse too, for anyone who skips the page."""
    ctx = current()
    if ctx.face_match is not None and ctx.face_refs is not None and not ctx.face_refs.has(session_id):
        raise HTTPException(409, {"reason": "photo_required", "detail": "Take your photo in the setup check before you start."})


@router.post("/sessions/{session_id}/mcq/start")
def mcq_start(session_id: str) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    if _mcq(s).started_at is None:
        _require_consent(s)
        _require_setup_photo(session_id)
        s.setdefault("test_started_at", time.time())  # the test really begins now, not when the link was opened
    _mcq(s).start(time.time())
    return _mcq_state(s)


@router.get("/sessions/{session_id}/mcq")
def mcq_state(session_id: str) -> Dict[str, Any]:
    return _mcq_state(_session(session_id))


@router.put("/sessions/{session_id}/mcq/answer")
def mcq_answer(session_id: str, body: McqAnswerIn) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    try:
        if body.text is not None:
            _mcq(s).answer_text(time.time(), body.question_id, body.text)
        else:
            _mcq(s).answer(time.time(), body.question_id, body.choices)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"saved": True, "answered": _mcq(s).answered}


@router.post("/sessions/{session_id}/mcq/submit")
def mcq_submit(session_id: str) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    try:
        _mcq(s).submit(time.time())
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return _mcq_state(s)  # the candidate is told it was saved, not the score


@router.post("/sessions/{session_id}/interview/start")
def interview_start(session_id: str) -> Dict[str, Any]:
    s = _session(session_id)
    iv: Interview = s["interview"]
    mcq: Optional[McqRound] = s.get("mcq")
    if mcq is not None:
        mcq.tick(time.time())
        if not mcq.done and iv.phase is Phase.NOT_STARTED:
            raise HTTPException(409, "finish the multiple-choice questions first")
    if iv.phase is Phase.NOT_STARTED:
        if mcq is None:  # with a knowledge round, the agreement and the photo were already required when that round started
            _require_consent(s)
            _require_setup_photo(session_id)
            s.setdefault("test_started_at", time.time())
        iv.start()
    return _interview_state(s, session_id=session_id)


@router.get("/sessions/{session_id}/interview")
def interview_state(session_id: str) -> Dict[str, Any]:
    return _interview_state(_session(session_id), session_id=session_id)


@router.post("/sessions/{session_id}/interview/window")
def interview_open_window(session_id: str) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    try:
        s["interview"].open_window(time.time())
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return _interview_state(s, session_id=session_id)


MAX_ANSWER_CHARS = 20000  # about 3,000 words: a five-minute spoken answer is a few hundred


class AnswerIn(BaseModel):
    transcript: str = Field(default="", max_length=MAX_ANSWER_CHARS)
    source: str = Field(default="speech", max_length=20)


@router.post("/sessions/{session_id}/interview/answer")
def interview_answer(session_id: str, body: AnswerIn) -> Dict[str, Any]:
    ctx = current()
    # The browser submits as soon as it sees the server's "ended" event, which can be a moment before the backend has stored the
    # words from that listening socket. Give a still-open socket for this answer a short time to finish, BEFORE taking the session
    # lock (the socket's last step needs that lock). Never longer than 1.5 s.
    waited = 0.0
    while waited < 1.5 and any(k[0] == session_id for k in list(ctx.listening)):
        time.sleep(0.05)
        waited += 0.05
    s = _session(session_id)
    _refuse_if_ended(s)
    try:
        turn = s["interview"].current
        index = turn.index if turn is not None else -1
        transcript, source = body.transcript, body.source
        heard = ctx.live_transcripts.pop((session_id, index), None)
        if heard is not None and source != "typed":  # the words Whisper heard on the server win over the browser's copy (the same speech, worded differently)
            transcript, source = heard, "whisper"
        try:
            s["interview"].submit(time.time(), transcript, source)
        except ValueError:
            if not s["interview"].overdue(time.time()):
                raise
            # The browser sent it too late (it was gone, for example refreshing): keep only what the server itself heard in time.
            s["interview"].finalize_late(time.time(), heard or "", "whisper")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    if ctx.transcriber is not None and index >= 0 and s["interview"].turns[index].no_response \
            and ctx.media.exists("%s_%d.webm" % (session_id, index)):
        ctx.transcriber.enqueue(session_id, index)  # the browser heard nothing but a recording exists: let Amazon Transcribe try
    return _interview_state(s, session_id=session_id)


@router.post("/sessions/{session_id}/interview/next")
def interview_next(session_id: str) -> Dict[str, Any]:
    """Adaptive mode: try again to write the next question when the first attempt failed (the answer is already saved)."""
    s = _session(session_id)
    _refuse_if_ended(s)
    iv: Interview = s["interview"]
    if iv.phase is Phase.PREPARING:
        iv.prepare_next()
    return _interview_state(s, session_id=session_id)


@router.put("/sessions/{session_id}/interview/audio/{turn_index}")
async def interview_audio(session_id: str, turn_index: int, request: Request) -> Dict[str, Any]:
    """Store the recorded audio for a turn (raw body)."""
    data = await _read_capped(request, MAX_AUDIO_BYTES, "audio")  # read first (capped as it arrives), then do the database work off the event loop
    return await run_in_threadpool(_store_audio, session_id, turn_index, data)


@router.get("/sessions/{session_id}/interview/voice/{turn_index}")
async def interview_voice(session_id: str, turn_index: int) -> Response:
    """The audio of a question the candidate has been asked (Amazon Polly). 404 when Polly is off, so the browser's voice is used."""
    return await run_in_threadpool(_question_voice, session_id, turn_index)


def _question_voice(session_id: str, turn_index: int) -> Response:
    voice = current().voice
    if voice is None:
        raise HTTPException(404, "the browser voice is used")
    turns = _peek(session_id)["interview"].turns
    if not 0 <= turn_index < len(turns):  # only a question the candidate has already been asked
        raise HTTPException(404, "unknown turn")
    try:
        data = voice.audio(turns[turn_index].text)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:  # Polly down or not allowed: the browser reads the question instead
        logging.getLogger("screenkit").warning("Polly failed (%s)", type(exc).__name__)
        raise HTTPException(503, "voice unavailable")
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})


# ---------------------------------------------------------------------------------------------
# Open-source voice pipeline (VOICE_PIPELINE=open): Kokoro speaks, Silero VAD + faster-whisper listen
# ---------------------------------------------------------------------------------------------
def _asked_turn_text(session_id: str, turn_index: int) -> str:
    turns = _peek(session_id)["interview"].turns
    if not 0 <= turn_index < len(turns):  # only a question the candidate has already been asked
        raise HTTPException(404, "unknown turn")
    return turns[turn_index].text


def _speech():
    speech = current().speech
    if speech is None:
        raise HTTPException(404, "the browser voice is used")
    return speech


@router.get("/sessions/{session_id}/interview/speech/{turn_index}")
def interview_speech_plan(session_id: str, turn_index: int) -> Dict[str, Any]:
    """The question as sentences with the pause after each, so the browser can play sentence 1 while fetching sentence 2."""
    speech = _speech()
    try:
        return {"sentences": speech.plan(_asked_turn_text(session_id, turn_index))}
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger("screenkit").warning("Voice plan failed (%s)", type(exc).__name__)
        raise HTTPException(503, "voice unavailable")


@router.get("/sessions/{session_id}/interview/speech/{turn_index}/{sentence}")
async def interview_speech_sentence(session_id: str, turn_index: int, sentence: int) -> Response:
    return await run_in_threadpool(_speech_sentence, session_id, turn_index, sentence)


def _speech_sentence(session_id: str, turn_index: int, sentence: int) -> Response:
    speech = _speech()
    text = _asked_turn_text(session_id, turn_index)
    try:
        data = speech.sentence_audio(text, sentence)
    except IndexError:
        raise HTTPException(404, "no such sentence")
    except Exception as exc:
        logging.getLogger("screenkit").warning("Voice failed (%s)", type(exc).__name__)
        raise HTTPException(503, "voice unavailable")
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/sessions/{session_id}/interview/clip/{name}")
async def interview_clip(session_id: str, name: str) -> Response:
    """A ready-made clip: an acknowledgement after each answer, or "Take your time. I'm still listening."."""
    return await run_in_threadpool(_clip, session_id, name)


def _clip(session_id: str, name: str) -> Response:
    _peek(session_id)  # only for a real session
    if not re.fullmatch(r"[a-z_]{2,30}", name):
        raise HTTPException(404, "no such clip")
    try:
        data = _speech().clip(name)
    except HTTPException:
        raise
    except KeyError:
        raise HTTPException(404, "no such clip")
    except Exception as exc:
        logging.getLogger("screenkit").warning("Voice clip failed (%s)", type(exc).__name__)
        raise HTTPException(503, "voice unavailable")
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})


def _ws_context(websocket: WebSocket) -> Any:
    contexts = websocket.app.state.contexts
    path = websocket.url.path
    return contexts["demo"] if "demo" in contexts and path.startswith("/demo/") else contexts["prod"]


def _listen_window(ctx: Any, session_id: str, turn_index: int) -> Optional[float]:
    """Seconds left in the open answer window for this turn, or None when listening is not allowed now.
    Runs the same session lock and save as a web request (HTTP middleware does not run for WebSockets)."""
    from .context import begin_request, finish, reset
    unit, tokens = begin_request(ctx)
    ok = False
    try:
        s = SESSIONS.get(session_id)
        if not s or s["monitor"].ended:
            return None
        iv: Interview = s["interview"]
        now = time.time()
        iv.tick(now)
        turn = iv.current
        ok = True
        if iv.phase is not Phase.ANSWERING or turn is None or turn.index != turn_index or iv.window is None:
            return None
        return max(1.0, iv.window.remaining(now))
    finally:
        try:
            finish(unit, ok)
        finally:
            reset(tokens)


@router.websocket("/sessions/{session_id}/interview/listen/{turn_index}")
async def interview_listen(websocket: WebSocket, session_id: str, turn_index: int) -> None:
    """Live listening for one answer: the browser streams 16 kHz mono PCM16 audio; Silero VAD finds speech, faster-whisper
    writes it down and the end-of-answer rules decide when it is over. Events go back as JSON. Only for the current
    question while its answer window is open; the longest answer is the time left in that window."""
    ctx = _ws_context(websocket)
    if ctx.listen is None or not re.fullmatch(r"[0-9a-f]{32}", session_id):
        await websocket.close(code=4404)
        return
    remaining = await run_in_threadpool(_listen_window, ctx, session_id, turn_index)
    if remaining is None:
        await websocket.close(code=4409)
        return
    key = (session_id, turn_index)
    if key in ctx.listening or len(ctx.listening) >= MAX_LISTENING_SOCKETS:  # one socket per answer; a cap on the whole server
        await websocket.close(code=4429)
        return
    ctx.listening.add(key)
    transcript = None
    try:
        try:
            handle = await ctx.listen.start(remaining)  # the listener, or the AI service connection, BEFORE we accept the browser
        except Exception as exc:
            logging.getLogger("screenkit").warning("Live listening not available (%s)", type(exc).__name__)
            await websocket.close(code=4503)  # refused during the handshake: the browser falls back to its own speech recognition
            return
        await websocket.accept()
        started = time.monotonic()
        try:
            reason, transcript = await ctx.listen.relay(websocket, remaining, handle)
        except Exception as exc:
            logging.getLogger("screenkit").warning("Live listening failed (%s)", type(exc).__name__)
            reason, transcript = "error", None
            try:
                await websocket.close(code=1011)
            except Exception:
                pass
        # Keep the words only if this question is still the one being answered: a late result for an answered or abandoned turn is
        # dropped. Done while the socket still counts as open, so an answer submitted right now waits for it (see interview_answer).
        if transcript is not None and await run_in_threadpool(_listen_window, ctx, session_id, turn_index) is not None:
            ctx.live_transcripts[key] = _merge_heard(ctx.live_transcripts.get(key), transcript)  # a refresh opens a second connection: keep both parts
            while len(ctx.live_transcripts) > 200:  # never grows without limit
                ctx.live_transcripts.pop(next(iter(ctx.live_transcripts)))
    finally:
        ctx.listening.discard(key)
    logging.getLogger("screenkit").info("listen %s turn %d -> %s after %.1f s", session_id[:8], turn_index, reason, time.monotonic() - started)


def _media_response(key: str, media_type: str, missing: str) -> Response:
    """A recording from the local disk, or (when it lives in S3) a redirect to a signed link that works for a few minutes."""
    media = current().media
    path = media.local_path(key)
    if path is not None:
        return FileResponse(path, media_type=media_type)
    url = media.url(key) if hasattr(media, "url") else None
    if url is None:
        raise HTTPException(404, missing)
    return RedirectResponse(url, status_code=307)


def _store_audio(session_id: str, turn_index: int, data: bytes) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    iv: Interview = s["interview"]
    if not 0 <= turn_index < len(iv.turns):
        raise HTTPException(404, "unknown turn")
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413 if data else 400, "audio missing or too large")
    ctx = current()
    ctx.media.put("%s_%d.webm" % (session_id, turn_index), data)
    if ctx.speakers is not None and not s["monitor"].ended:
        _background_second_voice_check(ctx, s, session_id, turn_index, data, answered_at=time.time())
    return {"bytes": len(data)}


MAX_VOICE_CHECKS_RUNNING = 6  # background voice checks at once on this server; the model work is heavy


def _background_second_voice_check(ctx: Any, s: Dict[str, Any], session_id: str, turn_index: int, data: bytes, answered_at: float) -> None:
    """The second-voice check runs after the answer is saved, in its own thread, never slowing the candidate down. One per
    answer at a time, and a cap on the server: a re-upload of the same answer or a flood of uploads cannot start more."""
    key = (session_id, turn_index)
    with ctx.voice_checks_lock:
        if key in ctx.voice_checks or len(ctx.voice_checks) >= MAX_VOICE_CHECKS_RUNNING:
            logging.getLogger("screenkit").info("voice checks skipped for %s turn %d: already running or the server is busy", session_id[:8], turn_index)
            _note_voice_problem(s, "skipped")  # the reviewer must be able to tell "not checked" from "checked and fine"
            return
        ctx.voice_checks.add(key)

    def run() -> None:
        try:
            _check_second_voice(ctx, session_id, turn_index, data, answered_at)
        finally:
            with ctx.voice_checks_lock:
                ctx.voice_checks.discard(key)

    threading.Thread(target=run, daemon=True).start()


def _note_voice_problem(s: Dict[str, Any], kind: str) -> None:
    """Count a check that did not run ('skipped': busy or already running) or failed ('errors'), on the session being handled."""
    record = _identity(s).setdefault("second_voice", {"checks": 0, "turns": []})
    record[kind] = record.get(kind, 0) + 1


def _in_unit(ctx: Any, actor: str, work: Any) -> None:
    """Run `work(session_or_None)` for a background check in its own unit of work, so the result is saved with the session."""
    from .context import begin_request, finish, reset
    unit, tokens = begin_request(ctx)
    ok = False
    try:
        set_actor(actor)
        work()
        ok = True
    finally:
        try:
            finish(unit, ok)
        finally:
            reset(tokens)


def _flag_time(s: Dict[str, Any], answered_at: float) -> float:
    """When the flag belongs on the recording: when the answer was given, not when the slow check finished."""
    return max(0.0, answered_at - s.get("started_at", answered_at))


def _check_second_voice(ctx: Any, session_id: str, turn_index: int, data: bytes, answered_at: float) -> None:
    """More than one voice in a saved answer becomes a logged-only integrity flag for a reviewer (never a warning)."""
    log = logging.getLogger("screenkit")
    try:
        details = ctx.speakers.details(data) if hasattr(ctx.speakers, "details") else {"speakers": ctx.speakers.count(data)}
    except Exception as exc:
        log.warning("Second-speaker check failed (%s)", type(exc).__name__)
        details = None

    def save() -> None:
        s = SESSIONS.get(session_id)
        if not s:
            return
        if details is None:
            _note_voice_problem(s, "errors")
            return
        speakers = int(details.get("speakers", 0))
        record = _identity(s).setdefault("second_voice", {"checks": 0, "turns": []})
        record["checks"] += 1
        if speakers >= 2:
            record["turns"].append({"turn": turn_index, "speakers": speakers, "talk_seconds": details.get("talk_seconds")})
            s["monitor"].record("second_voice", _flag_time(s, answered_at), 0.0)
            ctx.audit("integrity.second_voice", session_id, {"turn": turn_index, "speakers": speakers})
    _in_unit(ctx, "speakers", save)


@router.get("/sessions/{session_id}/interview/transcript", dependencies=RECRUITER)
def interview_transcript(session_id: str) -> List[Dict[str, Any]]:
    """Recruiter view of the question-by-question transcript."""
    return _peek(session_id)["interview"].transcript()


@router.post("/sessions/{session_id}/events")
def integrity_event(session_id: str, body: EventIn) -> Dict[str, Any]:
    s = _session(session_id)
    try:
        outcome = s["monitor"].record(body.type, body.t, body.duration)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return asdict(outcome)


# ---------------------------------------------------------------------------------------------
# Coding step (F29, F30, F33)
# ---------------------------------------------------------------------------------------------
class CodeIn(BaseModel):
    code: Optional[str] = Field(default=None, max_length=20000)
    task_id: Optional[str] = Field(default=None, max_length=60)  # which task of the coding round


class InputEventIn(BaseModel):
    t: float = Field(ge=0, le=86400, allow_inf_nan=False)
    kind: str = Field(max_length=20)
    chars: int = Field(default=0, ge=0, le=1_000_000)


class InputBatchIn(BaseModel):
    events: List[InputEventIn] = Field(max_length=500)
    task_id: Optional[str] = Field(default=None, max_length=60)


class FinalIn(BaseModel):
    task_ids: List[str] = Field(default=[], max_length=6)


class SubmitIn(BaseModel):
    code: Optional[str] = Field(default=None, max_length=20000)
    task_id: Optional[str] = Field(default=None, max_length=60)
    task_ids: Optional[List[str]] = Field(default=None, max_length=6)  # the final marks, sent together with the hand-in


def _coding(s: Dict[str, Any]) -> Any:
    c = s.get("coding")
    if c is None:
        raise HTTPException(409, "coding step has not started")
    return c


def _need_code(body: Any) -> str:
    if body.code is None:
        raise HTTPException(422, "code is required")
    return body.code


def _window_view(w: Any, now: float) -> Dict[str, Any]:
    return {"state": w.state.value, "remaining": w.remaining(now), "duration": w.duration,
            "deadline": now + w.remaining(now), "server_time": now, "warning_seconds": w.warning_seconds}


def _task_view(task: Any) -> Dict[str, Any]:
    stdio = task.mode == "stdio"
    return {"id": task.id, "title": task.title, "prompt": task.prompt, "function_name": task.function_name,
            "language": task.language, "language_label": language(task.language).label, "mode": task.mode,
            # function tasks show calls and results; input and output tasks show what goes in and what must come out
            "visible_tests": ([{"input": t.args[0], "expected": t.expected} for t in task.visible] if stdio
                              else [{"args": t.args, "expected": t.expected} for t in task.visible]),
            "hidden_test_count": len(task.hidden)}


def _coding_state(s: Dict[str, Any]) -> Dict[str, Any]:
    c = _coding(s)
    now = time.time()
    events = c.tick(now)
    w = c.window
    tasks = []
    for tid in c.order:
        wk = c.work[tid]
        t = {**_task_view(c.current_task(tid)), "saved_code": wk.saved_code, "edited": wk.edited_at > 0, "final": tid in c.final}
        if wk.submission is not None:  # the candidate sees visible results only, never hidden test details
            t["submission"] = {"visible_passed": wk.submission.visible_passed, "visible_total": wk.submission.visible_total}
        tasks.append(t)
    return {"kind": "round", "pick": c.pick, "languages": [{"id": l, "label": language(l).label} for l in c.languages], "tasks": tasks, "final": list(c.final), "window": _window_view(w, now),
            "events": events, "submitted": c.done, "auto_submitted": c.auto_submitted, "session_ended": s["monitor"].ended}


@router.post("/sessions/{session_id}/coding/start")
def coding_start(session_id: str) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    _require_consent(s)
    if s["interview"].phase is not Phase.DONE:
        raise HTTPException(409, "finish the spoken questions first")
    if s.get("coding") is None:
        cfg: Settings = s["settings"]
        offered = _offered_languages(cfg)
        if not offered:
            raise HTTPException(503, "The code sandbox has none of the languages for this test installed.")
        if tuple(cfg.coding_languages) == ("javascript",):
            tasks, choices = tasks_for(session_id, cfg.coding_task_count), ()  # the original JavaScript function questions
        else:  # input and output questions: the candidate picks the language on each question
            problems = select_problems(ROLES[s["role_id"]]["skills"], cfg.coding_task_count, current().store.coding_problems(),
                                       ROLES[s["role_id"]].get("level"), rng=random.Random(secrets.randbits(64)),
                                       secondary=ROLES[s["role_id"]].get("secondary_skills", []))  # the role's skills, a fresh draw per candidate
            if len(problems) < cfg.coding_task_count:
                raise HTTPException(409, "There are not enough approved coding questions for this test yet.")
            tasks = tasks_for(session_id, cfg.coding_task_count, offered[0], stdio_tasks(offered[0], problems))
            choices = tuple(offered) if len(offered) > 1 else ()
        s["coding"] = CodingRound(tasks, cfg.coding_pick, cfg.coding_round_seconds, cfg.coding_round_warning_seconds, current().runner,
                                  0, s["extra_time_pct"], choices)
    s["coding"].start(time.time())
    return _coding_state(s)


@router.get("/sessions/{session_id}/coding")
def coding_state(session_id: str) -> Dict[str, Any]:
    return _coding_state(_session(session_id))


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(409, str(exc))


@router.put("/sessions/{session_id}/coding/code")
def coding_save(session_id: str, body: CodeIn) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    c = _coding(s)
    try:
        c.save(time.time(), body.task_id or "", _need_code(body))
    except ValueError as exc:
        raise _bad(exc)
    return {"saved": True}


@router.post("/sessions/{session_id}/coding/run")
def coding_run(session_id: str, body: CodeIn) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    c = _coding(s)
    try:
        results = c.run_visible(time.time(), body.task_id or "", _need_code(body))
    except PermissionError as exc:
        raise HTTPException(429, str(exc))
    except ValueError as exc:
        raise _bad(exc)
    except RunnerUnavailable as exc:
        raise HTTPException(503, str(exc))
    return {"results": [{"index": r.index, "passed": r.passed, "actual": r.actual, "error": r.error} for r in results]}


class LanguageIn(BaseModel):
    task_id: str = Field(max_length=60)
    language: str = Field(max_length=20)
    code: Optional[str] = Field(default=None, max_length=20000)  # the code on screen, so nothing typed since the last save is lost


@router.put("/sessions/{session_id}/coding/language")
def coding_language(session_id: str, body: LanguageIn) -> Dict[str, Any]:
    """Choose the language for one question. Returns the code for that language (its starter, or what was written before)."""
    s = _session(session_id)
    _refuse_if_ended(s)
    c = _coding(s)
    try:
        code = c.set_language(time.time(), body.task_id, body.language, body.code)
    except ValueError as exc:
        raise _bad(exc)
    return {"language": body.language, "language_label": language(body.language).label, "saved_code": code}


@router.put("/sessions/{session_id}/coding/final")
def coding_final(session_id: str, body: FinalIn) -> Dict[str, Any]:
    """Mark which questions count (the round allows exactly `pick`; fewer can be saved while still deciding)."""
    s = _session(session_id)
    _refuse_if_ended(s)
    c = _coding(s)
    try:
        c.set_final(time.time(), body.task_ids)
    except ValueError as exc:
        raise _bad(exc)
    return {"final": list(c.final)}


@router.post("/sessions/{session_id}/coding/submit")
def coding_submit(session_id: str, body: SubmitIn) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    c = _coding(s)
    try:
        if body.code is not None and body.task_id:  # the browser sends the code it is showing together with the hand-in
            c.save(time.time(), body.task_id, body.code, grace=True)
        if not c.done and body.task_ids is None and len(c.final) != c.pick:
            raise ValueError("mark %d question%s as final before submitting" % (c.pick, "" if c.pick == 1 else "s"))
        c.submit(time.time(), body.task_ids)
    except ValueError as exc:
        raise _bad(exc)
    except RunnerUnavailable as exc:
        raise HTTPException(503, str(exc))
    return _coding_state(s)


@router.post("/sessions/{session_id}/coding/input")
def coding_input(session_id: str, body: InputBatchIn) -> Dict[str, Any]:
    """Paste and keystroke events are logged (F33); the page itself refuses pastes from outside it. Flags also go to the integrity log."""
    s = _session(session_id)
    c = _coding(s)
    batch = [InputEvent(e.t, e.kind, max(0, e.chars)) for e in body.events if e.kind in ("type", "paste", "delete", "other")]
    try:
        c.log_input(body.task_id or "", batch)
    except ValueError as exc:
        raise _bad(exc)
    report = analyze(batch)
    for flag in report["flags"]:  # type: ignore[attr-defined]
        s["monitor"].record("paste" if flag["type"] == "paste" else "keystroke_anomaly", flag["t"], 0.0)
    return {"logged": len(batch)}


@router.get("/sessions/{session_id}/coding/report", dependencies=RECRUITER)
def coding_report(session_id: str) -> Dict[str, Any]:
    """Recruiter view: submission with hidden test totals and the typing analysis."""
    s = _peek(session_id)
    c = _coding(s)
    return {"tasks": [{"task": i, "final": i in c.final,
                       "submission": c.work[i].submission.recruiter_view() if c.work[i].submission else None,
                       "typing": c.typing_report(i)} for i in c.order], "typing": c.typing_report()}


# ---------------------------------------------------------------------------------------------
# Dashboards (recruiter and admin views)
# ---------------------------------------------------------------------------------------------
def _row(inv: Any, parts: Optional[Dict[str, Any]], role: Dict[str, Any]) -> Dict[str, Any]:
    """One dashboard row: the invitation and the role, and (when the candidate has started) the summary of their session (see _state_parts)."""
    row: Dict[str, Any] = {
        "invitation_id": inv.id, "session_id": inv.session_id, "name": inv.candidate_name,
        "email": inv.candidate_email, "role_id": inv.role_id, "role_title": role["title"],
        "slot_start": inv.slot_start, "open_link": inv.open_link, "interview_mode": inv.interview_mode, "invite_sent_at": inv.invite_sent_at,
        "link_closes_at": current().invites.window(inv)[1], "status": "invited", "interview": None, "coding": None, "score": None, "decision": None,
        "integrity": {"warnings": 0, "ended": False, "typing_flags": 0},
    }
    if parts is None:
        if time.time() > row["link_closes_at"]:
            row["status"] = "no_show"  # the invitation was sent and nobody joined before the link stopped working
        return row
    for key in ("status", "interview", "mcq", "coding", "score", "decision", "integrity"):
        if key in parts:
            row[key] = parts[key]  # shared with the kept summary: callers add keys to the row, they never change these
    row["status"] = effective_status(parts["status"], parts.get("test_started_at"), parts.get("extra_time_pct", 0), row["link_closes_at"], time.time())
    return row


@demo_router.get("/auth/me")
def demo_me() -> Dict[str, Any]:
    """The sandbox has no sign-in. This tells the web app it is in the demo."""
    return {"user": DEMO_USER.public(), "demo": True, "mfa_setup_required": False}


@router.get("/dashboard", dependencies=RECRUITER)
def dashboard() -> Dict[str, Any]:
    roles_by_id = dict(ROLES.items())
    states = _all_states()
    rows = [_row(inv, states.get(inv.session_id) if inv.session_id else None, roles_by_id[inv.role_id])
            for inv in INVITES.all() if inv.role_id in roles_by_id]
    rows.sort(key=lambda r: r["slot_start"], reverse=True)
    counts = Counter(r["status"] for r in rows)
    flagged = sum(1 for r in rows if r["integrity"]["warnings"] or r["integrity"]["typing_flags"] or r["integrity"]["ended"])
    roles = []
    for rid, role in roles_by_id.items():
        mine = [r for r in rows if r["role_id"] == rid]
        roles.append({"id": rid, "title": role["title"], "skills": role["skills"],
                      "question_count": role["settings"].scenario_count,  # the spoken questions a candidate gets
                      "candidates": len(mine), "completed": sum(1 for r in mine if r["status"] == "completed")})
    return {
        "stats": {"roles": len(roles_by_id), "candidates": len(rows), "completed": counts.get("completed", 0),
                  "in_progress": counts.get("mcq", 0) + counts.get("interview", 0) + counts.get("coding", 0),
                  "flagged": flagged, "ended": counts.get("ended", 0)},
        "status_breakdown": [{"status": k, "count": counts.get(k, 0)} for k in STATUS_ORDER],
        "roles": roles,
        "candidates": rows,
    }


def _resume_skills(s: Dict[str, Any]) -> List[str]:
    """The skills the recruiter recorded for this candidate (from the resume). For reference only: questions follow the role's skills."""
    inv = current().invites.repo.by_id(s["invitation_id"])
    return list(inv.skills) if inv is not None else []


def _detail(session_id: str) -> Dict[str, Any]:
    s = _peek(session_id)  # inside a write request this is the live, already locked session
    role = ROLES[s["role_id"]]
    cfg: Settings = s["settings"]
    iv: Interview = s["interview"]
    m: IntegrityMonitor = s["monitor"]
    c: Any = s.get("coding")
    mcq: Optional[McqRound] = s.get("mcq")
    turns = [{"index": t.index, "text": t.text, "adaptive": t.adaptive,
              "transcript": t.transcript, "source": t.source, "no_response": t.no_response,
              "window_close_reason": t.window_close_reason,
              "words": len(t.transcript.split()) if t.transcript else 0,
              "has_audio": current().media.exists("%s_%d.webm" % (session_id, t.index))} for t in iv.turns]
    def _task_detail(task: Any, saved_code: str, sub: Any, typing: Any, final: bool = True, done: bool = False) -> Dict[str, Any]:
        return {
            "task": {"id": task.id, "title": task.title, "prompt": task.prompt, "language": task.language,
                     "language_label": language(task.language).label},
            "code": sub.code if sub else saved_code, "submitted": done,
            "auto_submitted": bool(sub and sub.auto_submitted), "final": final,
            "visible": [{"index": r.index, "passed": r.passed, "actual": r.actual, "error": r.error}
                        for r in (sub.results if sub else []) if not r.hidden],
            "hidden": [r.passed for r in (sub.results if sub else []) if r.hidden],
            "typing": typing,
        }

    coding = None
    if isinstance(c, CodingRound):
        shown = [_task_detail(c.current_task(i), c.work[i].saved_code, c.work[i].submission, c.typing_report(i), i in c.final, c.done)
                 for i in c.order]
        first = next((t for t in shown if t["final"]), shown[0])
        coding = {**first, "kind": "round", "pick": c.pick, "tasks": shown, "submitted": c.done, "typing": c.typing_report()}
    mcq_detail = None
    if mcq is not None:
        res = mcq.result
        questions = []
        for q in mcq.questions:
            if q.type == "theory":
                questions.append({"id": q.id, "type": "theory", "text": q.text, "skill": q.skill, "level": q.level, "options": [], "correct": [],
                                  "chosen": [], "is_correct": None, "answer_text": mcq.texts.get(q.id, ""), "rubric": list(q.rubric)})
            else:
                questions.append({"id": q.id, "type": "mcq", "text": q.text, "skill": q.skill, "level": q.level, "options": list(q.options),
                                  "correct": [q.options[i] for i in q.answer], "chosen": [q.options[i] for i in mcq.answers.get(q.id, [])],
                                  "is_correct": bool(res and res.by_question.get(q.id)), "answer_text": "", "rubric": []})
        mcq_detail = {"submitted": mcq.done, "total": len(mcq.questions), "mcq_total": mcq.mcq_total, "theory_total": mcq.theory_total,
                      "answered": mcq.answered, "correct": res.correct if res else None, "auto_submitted": bool(res and res.auto_submitted),
                      "by_skill": res.by_skill if res else {}, "questions": questions}
    return {
        "session_id": session_id,
        "candidate": {"name": s["candidate_name"], "email": s["candidate_email"], "extra_time_pct": s["extra_time_pct"],
                      "skills": _resume_skills(s)},
        "role": {"id": s["role_id"], "title": role["title"], "skills": role["skills"], "secondary_skills": role.get("secondary_skills", []),
                 "client_name": (current().store.get_client(role["client_id"]) or {}).get("name", "") if role.get("client_id") else "",
                 "client_req_number": role.get("client_req_number", ""), "mode": iv.mode,
                 "question_count": cfg.scenario_count},
        "status": _status(s),
        "setup": s.get("setup"),
        "identity": s.get("identity"),
        "consent": _consent_view(s),
        "video": _video_info(session_id, s),
        "interview": {"turns": turns, "answered": sum(1 for t in iv.turns if t.transcript),
                      "total_questions": iv.total_questions},
        "mcq": mcq_detail,
        "coding": coding,
        "integrity": {
            "events": [{"type": e.type, "t": e.t, "duration": e.duration, "counted": e.counted,
                        "clip": list(m.clip_range(e.t))} for e in m.events],
            "counts": m.counts,
            "limits": {"looking_away": cfg.looking_away_limit, "tab_switch": cfg.tab_switch_limit}, "tab_away_seconds": cfg.tab_away_seconds,
            "ended": m.ended, "ended_by": m.ended_by, "reinstatements": m.reinstatements,
            "reinstate_allowed": _reinstate_allowed(s),
        },
    }


@router.get("/sessions/{session_id}/detail", dependencies=RECRUITER)
def session_detail(session_id: str) -> Dict[str, Any]:
    return _detail(session_id)


class ReinstateIn(BaseModel):
    reviewer: str = Field(default="", max_length=200)  # ignored when someone is signed in
    note: str = Field(min_length=1, max_length=4000)


def _reinstate_allowed(s: Dict[str, Any]) -> bool:
    """Whether a reviewer may reinstate this session: the Admin screen's setting, unless the role set its own."""
    role = ROLES.get(s.get("role_id")) or {}
    if "reinstate_allowed" in (role.get("overrides") or {}):
        return bool(s["monitor"].settings.reinstate_allowed)
    return bool(current().defaults.reinstate_allowed)


@router.post("/sessions/{session_id}/integrity/reinstate", dependencies=RECRUITER)
def reinstate(session_id: str, body: ReinstateIn, request: Request) -> Dict[str, Any]:
    s = _session(session_id)
    reviewer = _reviewer_name(request, body.reviewer)
    s["monitor"].settings = replace(s["monitor"].settings, reinstate_allowed=_reinstate_allowed(s))  # follows the Admin screen, also for tests under way
    try:
        s["monitor"].reinstate(reviewer, body.note, time.time() - s["started_at"])
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    current().audit("integrity.reinstate", session_id, {"reviewer": reviewer, "note": body.note})
    return _detail(session_id)


@router.get("/sessions/{session_id}/interview/audio/{turn_index}", dependencies=RECRUITER)
def interview_audio_file(session_id: str, turn_index: int) -> Response:
    _peek(session_id)
    return _media_response("%s_%d.webm" % (session_id, turn_index), "audio/webm", "no audio for this turn")


def _limit_heavy(request: Request) -> None:
    """The sandbox is open to anyone, so its expensive actions (which run code and write data) are rate limited."""
    ip = client_ip(request)
    if current().heavy_throttle is not None and not current().heavy_throttle.allow(ip):
        raise HTTPException(429, {"reason": "too_many_requests", "message": "Please wait a few minutes before trying that again."})


@demo_router.post("/sandbox/seed", dependencies=RECRUITER)
def demo_seed(request: Request) -> Dict[str, int]:
    """Add sample roles and candidates in every state so the dashboards have something to show."""
    _limit_heavy(request)
    ctx = current()
    return demo_data.seed(ROLES, INVITES, _make_session_for_seed, SESSIONS, ctx.runner, ctx.defaults,
                          lambda: uuid.uuid4().hex, _score_demo_session)


def _score_demo_session(session_id: str) -> None:
    s = SESSIONS[session_id]
    _run_scoring(s)
    if s["candidate_name"] == "Priya Sharma":
        s.setdefault("decisions", []).append({"decision": "advance", "reviewer": "Meera", "t": time.time(),
                                              "note": "Clear method in every answer and all hidden tests pass."})


def _make_session_for_seed(inv: Any) -> None:
    _make_session(inv)


@demo_router.post("/sandbox/reset", dependencies=RECRUITER)
def demo_reset(request: Request) -> Dict[str, bool]:
    _limit_heavy(request)
    ctx = current()
    ctx.store.clear_all()
    ctx.media.clear()
    return {"ok": True}


@demo_router.post("/sandbox/candidate", dependencies=RECRUITER)
def demo_candidate(request: Request) -> Dict[str, Any]:
    """Create a short demo role and a fresh invite so you can walk through the candidate experience."""
    _limit_heavy(request)
    ctx = current()
    role = next((r for _, r in ROLES.items() if r.get("title") == "Live demo role"), None)
    if role is None:
        rid = uuid.uuid4().hex
        role = {"id": rid, "title": "Live demo role", "skills": ["python", "sql"], "notes": "Created by the demo button.",
                "settings": resolve(ctx.defaults, {"scenario_window_seconds": 60, "coding_round_seconds": 900,
                                                   "coding_round_warning_seconds": 120})}
        ROLES[rid] = role
    inv, token = INVITES.create(role["id"], "Alex Morgan", "alex.morgan@example.com", time.time())
    return {"token": token, "invitation_id": inv.id}


# ---------------------------------------------------------------------------------------------
# Question bank (F08, F09, F13): browse and plan for staff, import and retire for admins
# ---------------------------------------------------------------------------------------------
def _question_view(q: Any) -> Dict[str, Any]:
    d = {"id": q.id, "type": q.type, "skill": q.skill, "cluster": q.cluster, "level": q.level, "minutes": q.minutes,
         "status": q.status, "text": q.text}
    if q.type == "mcq":
        d["options"] = list(q.options)
        d["answer"] = [q.options[i] for i in q.answer]
    else:
        d["rubric"] = list(q.rubric)
    return d


class ImportIn(BaseModel):
    format: str = Field(pattern="^(csv|json)$")
    content: str = Field(max_length=5_000_000)
    dry_run: bool = False


class StatusIn(BaseModel):
    status: str


class LevelIn(BaseModel):
    level: int


def _is_sme(request: Request) -> bool:
    user = getattr(request.state, "user", None)
    return user is not None and user.role == "sme"


def _sme_may_only_approve_drafts() -> HTTPException:
    return HTTPException(403, {"reason": "sme_can_only_approve_drafts"})


class BulkStatusIn(BaseModel):
    ids: List[str] = Field(min_length=1, max_length=2000)
    status: str


class JdIn(BaseModel):
    text: str = Field(max_length=20000)


@router.get("/question-bank", dependencies=QUESTION_REVIEW)
def bank_list(type: Optional[str] = None, skill: Optional[str] = None, level: Optional[int] = None,
              status: Optional[str] = None, q: Optional[str] = None, limit: int = 300) -> Dict[str, Any]:
    items = current().store.questions(include_inactive=True)
    if type:
        items = [x for x in items if x.type == type]
    if skill:
        items = [x for x in items if x.skill == skill.strip().lower()]
    if level:
        items = [x for x in items if x.level == level]
    if status:
        items = [x for x in items if x.status == status]
    if q:
        needle = q.strip().lower()
        items = [x for x in items if needle in x.text.lower() or needle in x.id.lower()]
    limit = max(1, min(limit, 1000))
    times = current().store.question_times()
    return {"total": len(items), "questions": [{**_question_view(x), **times.get(x.id, {})} for x in items[:limit]]}


@router.get("/question-bank/summary", dependencies=BANK_SUMMARY)
def bank_summary() -> Dict[str, Any]:
    """What the bank holds, for the role form: skills with their cluster and how many approved questions of each type and level."""
    skills: Dict[str, Dict[str, Any]] = {}
    for x in current().store.questions():
        e = skills.setdefault(x.skill, {"skill": x.skill, "cluster": x.cluster, "types": Counter(), "levels": Counter()})
        e["types"][x.type] += 1
        e["levels"][str(x.level)] += 1
        e["cluster"] = e["cluster"] or x.cluster
    rows = sorted(({**e, "types": dict(e["types"]), "levels": dict(e["levels"])} for e in skills.values()), key=lambda e: e["skill"])
    status_counts: Dict[str, Dict[str, int]] = {}  # every question in the bank, by type then status, so drafts show up too
    skills_by_status: Dict[str, set] = {}
    for x in current().store.questions(include_inactive=True):
        status_counts.setdefault(x.type, {}).setdefault(x.status, 0)
        status_counts[x.type][x.status] += 1
        skills_by_status.setdefault(x.status, set()).add(x.skill)
    return {"skills": rows, "status_counts": status_counts, "skills_by_status": {k: len(v) for k, v in skills_by_status.items()}, "levels": list(LEVELS), "level_labels": {str(k): v for k, v in LEVEL_LABELS.items()}, "types": list(QUESTION_TYPES), "statuses": list(STATUSES)}


@router.get("/question-bank/coverage", dependencies=RECRUITER)
def bank_coverage(skills: str = "", level: int = 2) -> Dict[str, Any]:
    """For a planned role: per skill, how many approved questions of each type fit the level (this level or one step either side)."""
    wanted = [s.strip().lower() for s in skills.split(",") if s.strip()]
    bank_now = current().store.questions()
    problems = current().store.coding_problems()
    rows = []
    for sk in wanted:
        fits = [x for x in bank_now if x.skill == sk and abs(x.level - level) <= 1]
        coding = sum(1 for p in problems if p.skill == sk and abs(p.level - level) <= 1)
        rows.append({"skill": sk, **{t: sum(1 for x in fits if x.type == t) for t in QUESTION_TYPES}, "coding": coding})
    kinds = (*QUESTION_TYPES, "coding")
    return {"level": level, "skills": rows, "gaps": [r["skill"] for r in rows if not any(r[t] for t in kinds)]}


@router.post("/question-bank/suggest-skills", dependencies=RECRUITER)
def bank_suggest(body: JdIn) -> Dict[str, Any]:
    return {"skills": suggest_skills(body.text, current().store.questions())}


@router.get("/question-bank/template", dependencies=ADMIN)
def bank_template() -> Dict[str, Any]:
    return {"csv": question_bank.TEMPLATE_CSV, "columns": question_bank.CSV_COLUMNS, "types": question_bank.QUESTION_TYPE_GUIDE}


@router.get("/question-bank/export", dependencies=ADMIN)
def bank_export(format: str = "json") -> Dict[str, Any]:
    if format not in ("json", "csv"):
        raise HTTPException(422, "format must be json or csv")
    return {"format": format, "content": question_bank.export_questions(current().store, format)}


@router.post("/question-bank/import", dependencies=ADMIN)
def bank_import(body: ImportIn) -> Dict[str, Any]:
    try:
        result = question_bank.import_questions(current().store, body.format, body.content, body.dry_run)
    except ValueError as exc:  # a file that cannot be read at all
        raise HTTPException(422, "Could not read the file: %s" % exc)
    if not body.dry_run:
        current().audit("question.import", None, {"created": result["created"], "updated": result["updated"], "rejected": len(result["errors"])})
    return result


@router.post("/question-bank/bulk-status", dependencies=QUESTION_REVIEW)
def bank_bulk_status(body: BulkStatusIn, request: Request) -> Dict[str, Any]:
    """Approve (or retire, or move to review) many questions at once, for example every draft that came from an import.
    An SME can only approve, and only drafts: anything else in the list is left as it is."""
    if body.status not in STATUSES:
        raise HTTPException(422, "status must be one of %s" % ", ".join(STATUSES))
    ids = body.ids
    if _is_sme(request):
        if body.status != "approved":
            raise _sme_may_only_approve_drafts()
        drafts = {x.id for x in current().store.questions(include_inactive=True) if x.status == "draft"}
        ids = [i for i in ids if i in drafts]
    changed = current().store.set_questions_status(ids, body.status) if ids else 0
    current().audit("question.bulk_status", "bulk", {"status": body.status, "count": changed})
    return {"status": body.status, "changed": changed}


@router.post("/question-bank/{question_id}/status", dependencies=QUESTION_REVIEW)
def bank_status(question_id: str, body: StatusIn, request: Request) -> Dict[str, Any]:
    if body.status not in STATUSES:
        raise HTTPException(422, "status must be one of %s" % ", ".join(STATUSES))
    if _is_sme(request):  # an SME approves a draft, nothing else
        existing = current().store.get_question(question_id)
        if existing is None:
            raise HTTPException(404, "unknown question")
        if body.status != "approved" or existing.status != "draft":
            raise _sme_may_only_approve_drafts()
    if not current().store.set_question_status(question_id, body.status):
        raise HTTPException(404, "unknown question")
    current().audit("question.status", question_id, {"status": body.status})
    return {"id": question_id, "status": body.status}


@router.put("/question-bank/{question_id}/level", dependencies=QUESTION_REVIEW)
def bank_level(question_id: str, body: LevelIn) -> Dict[str, Any]:
    """Correct a question's difficulty level (admins and SMEs). The status stays as it is."""
    if body.level not in LEVELS:
        raise HTTPException(422, "level must be one of %s" % ", ".join(str(x) for x in LEVELS))
    if not current().store.set_question_level(question_id, body.level):
        raise HTTPException(404, "unknown question")
    current().audit("question.level", question_id, {"level": body.level})
    return {"id": question_id, "level": body.level}


# ---------------------------------------------------------------------------------------------
# Coding question bank: browse for staff, import and retire for admins. Coding questions are language-neutral.
# ---------------------------------------------------------------------------------------------
def _problem_view(p: Any, detail: bool = False) -> Dict[str, Any]:
    d = {"id": p.id, "title": p.title, "skill": p.skill, "level": p.level, "status": p.status, "prompt": p.prompt,
         "visible_count": len(p.visible), "hidden_count": len(p.hidden)}
    if detail:
        d.update(problem_to_raw(p))
    return d


@router.get("/question-bank/coding", dependencies=QUESTION_REVIEW)
def coding_bank_list(skill: Optional[str] = None, level: Optional[int] = None, status: Optional[str] = None, q: Optional[str] = None,
                     limit: int = 300) -> Dict[str, Any]:
    items = current().store.coding_problems(include_inactive=True)
    everything = Counter(x.status for x in items)  # the whole coding bank by status, whatever the filters below
    times = current().store.coding_problem_times()
    if skill:
        items = [x for x in items if x.skill == skill.strip().lower()]
    if level:
        items = [x for x in items if x.level == level]
    if status:
        items = [x for x in items if x.status == status]
    if q:
        needle = q.strip().lower()
        items = [x for x in items if needle in x.title.lower() or needle in x.id.lower() or needle in x.prompt.lower()]
    return {"total": len(items), "bank_total": sum(everything.values()), "status_counts": dict(everything),
            "questions": [{**_problem_view(x, detail=True), **times.get(x.id, {})} for x in items[:max(1, min(limit, 500))]]}


@router.get("/question-bank/coding/template", dependencies=ADMIN)
def coding_bank_template() -> Dict[str, Any]:
    return {"json": question_bank.CODING_TEMPLATE_JSON, "csv": question_bank.CODING_TEMPLATE_CSV, "csv_columns": question_bank.CODING_CSV_COLUMNS}


@router.get("/question-bank/coding/export", dependencies=ADMIN)
def coding_bank_export(format: str = "json") -> Dict[str, Any]:
    if format not in ("json", "csv"):
        raise HTTPException(422, "format must be json or csv")
    return {"format": format, "content": question_bank.export_coding(current().store, format)}


@router.post("/question-bank/coding/import", dependencies=ADMIN)
def coding_bank_import(body: ImportIn) -> Dict[str, Any]:
    try:
        result = question_bank.import_coding(current().store, body.format, body.content, body.dry_run)
    except ValueError as exc:
        raise HTTPException(422, "Could not read the file: %s" % exc)
    if not body.dry_run:
        current().audit("coding.import", None, {"created": result["created"], "updated": result["updated"], "rejected": len(result["errors"])})
    return result


@router.post("/question-bank/coding/bulk-status", dependencies=QUESTION_REVIEW)
def coding_bank_bulk_status(body: BulkStatusIn, request: Request) -> Dict[str, Any]:
    from .core.coding import PROBLEM_STATUSES
    if body.status not in PROBLEM_STATUSES:
        raise HTTPException(422, "status must be one of %s" % ", ".join(PROBLEM_STATUSES))
    ids = body.ids
    if _is_sme(request):  # an SME approves drafts, nothing else
        if body.status != "approved":
            raise _sme_may_only_approve_drafts()
        drafts = {x.id for x in current().store.coding_problems(include_inactive=True) if x.status == "draft"}
        ids = [i for i in ids if i in drafts]
    changed = current().store.set_coding_problems_status(ids, body.status) if ids else 0
    current().audit("coding.bulk_status", "bulk", {"status": body.status, "count": changed})
    return {"status": body.status, "changed": changed}


@router.put("/question-bank/coding/{problem_id}/level", dependencies=QUESTION_REVIEW)
def coding_bank_level(problem_id: str, body: LevelIn) -> Dict[str, Any]:
    if body.level not in LEVELS:
        raise HTTPException(422, "level must be one of %s" % ", ".join(str(x) for x in LEVELS))
    if not current().store.set_coding_problem_level(problem_id, body.level):
        raise HTTPException(404, "unknown coding question")
    current().audit("coding.level", problem_id, {"level": body.level})
    return {"id": problem_id, "level": body.level}


@router.post("/question-bank/coding/{problem_id}/status", dependencies=QUESTION_REVIEW)
def coding_bank_status(problem_id: str, body: StatusIn, request: Request) -> Dict[str, Any]:
    from .core.coding import PROBLEM_STATUSES
    if body.status not in PROBLEM_STATUSES:
        raise HTTPException(422, "status must be one of %s" % ", ".join(PROBLEM_STATUSES))
    if _is_sme(request):  # an SME approves a draft, nothing else
        existing = next((x for x in current().store.coding_problems(include_inactive=True) if x.id == problem_id), None)
        if existing is None:
            raise HTTPException(404, "unknown coding question")
        if body.status != "approved" or existing.status != "draft":
            raise _sme_may_only_approve_drafts()
    if not current().store.set_coding_problem_status(problem_id, body.status):
        raise HTTPException(404, "unknown coding question")
    current().audit("coding.status", problem_id, {"status": body.status})
    return {"id": problem_id, "status": body.status}


# ---------------------------------------------------------------------------------------------
# Scorecard (F45 to F48, F50)
# ---------------------------------------------------------------------------------------------
def _run_scoring(s: Dict[str, Any]) -> None:
    s["scorecard"] = scorecard_service.score_session(s["interview"], s.get("coding"), current().scorer, s["settings"], s.get("mcq"))


def _scorecard_view(s: Dict[str, Any]) -> Dict[str, Any]:
    decisions = s.get("decisions", [])
    base = s.get("scorecard")
    if base is None:
        return {"scored": False, "decisions": decisions,
                "scorer": {"name": current().scorer.name, "version": current().scorer.version,
                           "is_placeholder": current().scorer.is_placeholder}}
    overrides = s.get("overrides", {})
    view = scorecard_service.assemble(base, overrides, s["settings"], s["interview"].total_questions)
    view.update({"scored": True, "decisions": decisions})
    return view


class OverrideIn(BaseModel):
    question_id: str = Field(max_length=80)
    rating: int = Field(ge=0, le=100)
    reviewer: str = Field(default="", max_length=200)  # ignored when someone is signed in
    note: str = Field(default="", max_length=4000)


def _reviewer_name(request: Request, typed: str) -> str:
    """Who a decision or a reinstatement belongs to: the signed-in account, never a name typed into the request. Without accounts (the demo
    sandbox, development and tests) there is nobody to ask, so a typed name is used, and it must not be blank."""
    ctx = current()
    if not ctx.demo and not ctx.config.auth_disabled:
        user = getattr(request.state, "user", None)
        if user is not None:
            return (user.name or user.email).strip()
    name = " ".join((typed or "").split())
    if not name:
        raise HTTPException(422, "Enter the reviewer's name.")
    return name


class DecisionIn(BaseModel):
    decision: str = Field(max_length=20)
    reviewer: str = Field(default="", max_length=200)  # ignored when someone is signed in: the decision is theirs
    note: str = Field(default="", max_length=4000)


@router.get("/sessions/{session_id}/scorecard", dependencies=RECRUITER)
def get_scorecard(session_id: str) -> Dict[str, Any]:
    return _scorecard_view(_peek(session_id))


@router.post("/sessions/{session_id}/scorecard/score", dependencies=RECRUITER)
def run_scorecard(session_id: str) -> Dict[str, Any]:
    s = _session(session_id)
    knowledge = s.get("mcq")
    if not any(t.transcript is not None for t in s["interview"].turns) and not (knowledge is not None and knowledge.answered):
        raise HTTPException(409, "nothing to score yet: the candidate has not answered a question")
    _run_scoring(s)
    current().audit("scorecard.score", session_id, {"scorer": current().scorer.name})
    return _scorecard_view(s)


@router.post("/sessions/{session_id}/scorecard/override", dependencies=RECRUITER)
def override_rating(session_id: str, body: OverrideIn, request: Request) -> Dict[str, Any]:
    s = _session(session_id)
    reviewer = _reviewer_name(request, body.reviewer)
    base = s.get("scorecard")
    if base is None:
        raise HTTPException(409, "score the session first")
    item = next((i for i in base["items"] if i["question_id"] == body.question_id), None)
    if item is None:
        raise HTTPException(404, "unknown question")
    try:
        rating = scorecard_service.validate_override(body.rating, reviewer, body.note, item.get("max_rating", 4))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    s.setdefault("overrides", {})[body.question_id] = {
        "question_id": body.question_id, "rating": rating, "reviewer": reviewer,
        "note": body.note.strip(), "t": time.time(), "model_rating": item["model_rating"]}
    current().audit("scorecard.override", session_id, {"question": body.question_id, "rating": rating,
                                                       "reviewer": reviewer, "note": body.note})
    return _scorecard_view(s)


@router.post("/sessions/{session_id}/decision", dependencies=RECRUITER)
def record_decision(session_id: str, body: DecisionIn, request: Request) -> Dict[str, Any]:
    s = _session(session_id)
    if body.decision not in scorecard_service.DECISIONS:
        raise HTTPException(422, "decision must be one of %s" % (scorecard_service.DECISIONS,))
    reviewer = _reviewer_name(request, body.reviewer)
    s.setdefault("decisions", []).append({"decision": body.decision, "reviewer": reviewer, "note": body.note.strip(), "t": time.time()})
    current().audit("decision.record", session_id, {"decision": body.decision, "reviewer": reviewer})
    return _scorecard_view(s)


# ---------------------------------------------------------------------------------------------
# Camera: setup check results and video recording (F20, F35)
# ---------------------------------------------------------------------------------------------
MAX_VIDEO_CHUNK_BYTES = 8 * 1024 * 1024
MAX_VIDEO_TOTAL_BYTES = 600 * 1024 * 1024  # about an hour at a low bitrate, with headroom


VIDEO_TYPES = {"video/webm": "webm", "video/mp4": "mp4"}  # what a browser can record: Chrome and Edge make webm, Safari makes mp4


MAX_VIDEO_PARTS = 20  # a page refresh starts a new part: this many is far more than any real test needs


def _video_key(session_id: str, s: Optional[Dict[str, Any]] = None, part: int = 0) -> str:
    """The name of one part of the recording. Part 0 keeps the original name (so older recordings still work); part N is `_video_pN`.
    It ends in .mp4 when the browser sent mp4 (Safari), otherwise .webm."""
    kind = ((s or {}).get("video") or {}).get("type", "video/webm")
    ext = VIDEO_TYPES.get(kind, "webm")
    return "%s_video.%s" % (session_id, ext) if part == 0 else "%s_video_p%d.%s" % (session_id, part, ext)


def _video_parts(v: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The recording's parts. A page refresh during the test starts a new camera recording, which is its own file: two recordings glued
    into one file would play only up to the refresh in many players. A recording made before parts existed is one part."""
    if not v:
        return []
    if "parts" in v:
        return v["parts"]
    return [{"n": 0, "next": v.get("next", 0), "bytes": v.get("bytes", 0), "chunks": v.get("chunks", 0), "start": v.get("start_offset", 0.0)}]


def _video_info(session_id: str, s: Dict[str, Any]) -> Dict[str, Any]:
    v = s.get("video")
    parts = _video_parts(v)
    media = current().media
    listed = [{"n": p["n"], "start": p["start"], "bytes": p["bytes"], "available": media.exists(_video_key(session_id, s, p["n"]))} for p in parts]
    return {"available": any(p["available"] for p in listed), "bytes": v["bytes"] if v else 0,
            "chunks": v["chunks"] if v else 0, "start_offset": parts[0]["start"] if parts else 0.0, "parts": listed}


class SetupIn(BaseModel):
    camera: bool
    face_detected: bool = False
    mic: bool = False
    lighting: str = "unknown"  # good, dim or unknown
    calibrated: bool = False
    note: str = Field(default="", max_length=300)


class ConsentIn(BaseModel):
    version: str = Field(max_length=40)


def _consent_for(s: Dict[str, Any]) -> str:
    """The consent wording with this test's real numbers: how long away from the window ends the test, and how long things are kept."""
    cfg = current().config
    return consent_text.consent_text(s["settings"].tab_away_seconds, cfg.media_retention_days, cfg.record_retention_days)


_STAGE_OF_STATUS = {"opened": "welcome", "mcq": "mcq", "interview": "interview", "coding": "coding", "completed": "done", "incomplete": "welcome"}
RELOAD_LOG_GAP_SECONDS = 5.0


@router.get("/sessions/{session_id}/progress")
def session_progress(session_id: str) -> Dict[str, Any]:
    """Where a candidate is, so the page can carry on from the right place after a refresh or a return. While a round is running, loading
    this is also logged for the reviewer ('page_reloaded', never counted against the candidate): the timers kept running meanwhile."""
    s = _session(session_id)
    status = session_status(s)
    stage = "ended" if s["monitor"].ended else _STAGE_OF_STATUS.get(status, "welcome")
    if stage in ("mcq", "interview", "coding"):
        last = current().identity_last
        now = time.time()
        if now - last.get((session_id, "reload"), 0.0) >= RELOAD_LOG_GAP_SECONDS:  # a page opened twice at once (development) is one reload
            last[(session_id, "reload")] = now
            s["monitor"].record("page_reloaded", _session_seconds(s), 0.0)
    ctx = current()
    return {"stage": stage, "consented": bool(s.get("consent")), "ended": bool(s["monitor"].ended),
            "photo_on_file": bool(ctx.face_refs is not None and ctx.face_refs.has(session_id)),
            "video_parts": len(_video_parts(s.get("video"))),  # a refresh starts the next recording part
            "elapsed_seconds": max(0.0, time.time() - s["consent"]["accepted_at"]) if s.get("consent") else 0.0}  # the page clock carries on from here


@router.get("/sessions/{session_id}/consent")
def get_consent(session_id: str) -> Dict[str, Any]:
    """The consent text the welcome page shows (one text, kept in the code), the privacy notice address, and what was already agreed."""
    s = _peek(session_id)
    return {"version": consent_text.CONSENT_VERSION, "text": _consent_for(s), "final": consent_text.CONSENT_FINAL,
            "privacy_url": current().config.privacy_notice_url or "/privacy", "accepted": s.get("consent")}


@router.post("/sessions/{session_id}/consent")
def accept_consent(session_id: str, body: ConsentIn) -> Dict[str, Any]:
    """The candidate agrees to the consent text. Saved with the session: which text (version and the words), when, and a fingerprint of the
    words. Agreeing again to the same text keeps the first record. Kept as long as the candidate's record (RECORD_RETENTION_DAYS)."""
    if body.version != consent_text.CONSENT_VERSION:  # the text changed while the page was open: the page must show the new one first
        raise HTTPException(409, {"reason": "consent_changed", "detail": "The consent text has changed. Reload the page and read it again."})
    s = _session(session_id)
    existing = s.get("consent")
    if existing and existing.get("version") == body.version:
        return {"accepted": existing}
    record = consent_text.new_record(time.time(), _consent_for(s))
    s["consent"] = record
    current().audit("consent.accepted", session_id, {"version": record["version"], "text_sha256": record["text_sha256"]})  # no personal data
    return {"accepted": record}


@router.post("/sessions/{session_id}/setup")
def record_setup(session_id: str, body: SetupIn) -> Dict[str, bool]:
    """The candidate's setup-check result, kept so a recruiter can see what the candidate's device could do."""
    s = _session(session_id)
    s["setup"] = {**(body.model_dump() if hasattr(body, "model_dump") else body.dict()), "t": time.time()}
    return {"ok": True}


@router.put("/sessions/{session_id}/video/{seq}")
async def upload_video_chunk(session_id: str, seq: int, request: Request, start: float = 0.0, part: int = 0) -> Dict[str, Any]:
    """Receives the camera recording in ordered chunks (raw body). `start` is when this part began recording, in seconds since the session
    clock started, so event times line up. `part` is 0 for the first recording; a page refresh starts the next one (part 1, 2, ...)."""
    data = await _read_capped(request, MAX_VIDEO_CHUNK_BYTES, "chunk")  # capped as it arrives (not read whole first), then the database work runs off the event loop
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return await run_in_threadpool(_store_video_chunk, session_id, seq, data, start, kind if kind in VIDEO_TYPES else "video/webm", part)


def _store_video_chunk(session_id: str, seq: int, data: bytes, start: float, kind: str = "video/webm", part: int = 0) -> Dict[str, Any]:
    s = _session(session_id)
    _refuse_if_ended(s)
    _require_consent(s)  # nothing is recorded before the candidate has agreed
    if not s.get("video"):  # a stored session without a recording has video = None
        s["video"] = {"bytes": 0, "chunks": 0, "start_offset": max(0.0, start), "type": kind, "parts": []}  # the first chunk says what the file is
    v = s["video"]
    if "parts" not in v:
        v["parts"] = _video_parts(v)  # a recording from before parts existed becomes part 0
    parts = v["parts"]
    if not data or len(data) > MAX_VIDEO_CHUNK_BYTES:
        raise HTTPException(413 if data else 400, "chunk missing or too large")
    if part < 0 or part > len(parts):
        raise HTTPException(409, {"reason": "part_gap", "expected_part": len(parts)})  # parts are made in order
    if part == len(parts):
        if part >= MAX_VIDEO_PARTS:
            raise HTTPException(409, {"reason": "too_many_parts"})
        parts.append({"n": part, "next": 0, "bytes": 0, "chunks": 0, "start": max(0.0, start)})  # the page was refreshed: a new recording
    elif part != len(parts) - 1:
        raise HTTPException(409, {"reason": "part_closed", "current_part": len(parts) - 1})  # an old page sending into a finished part
    p = parts[part]
    if seq < p["next"]:
        return {"next": p["next"], "duplicate": True, "part": part}  # a retry of a chunk we already have
    if seq > p["next"]:
        raise HTTPException(409, {"expected": p["next"]})  # a gap: the browser must resend in order
    if v["bytes"] + len(data) > MAX_VIDEO_TOTAL_BYTES:
        raise HTTPException(413, "recording is too large")
    current().media.append(_video_key(session_id, s, part), data)
    p["next"] += 1
    p["chunks"] += 1
    p["bytes"] += len(data)
    v["chunks"] += 1
    v["bytes"] += len(data)
    return {"next": p["next"], "duplicate": False, "part": part}


@router.get("/sessions/{session_id}/video", dependencies=RECRUITER)
def get_video(session_id: str, part: int = 0) -> Response:
    s = _peek(session_id)
    if part < 0 or part >= max(1, len(_video_parts(s.get("video")))):
        raise HTTPException(404, "no such part of the recording")
    return _media_response(_video_key(session_id, s, part), (s.get("video") or {}).get("type", "video/webm"), "no recording for this session")


# ---------------------------------------------------------------------------------------------
# Same-person check (ai/face_match). Only when FACE_MATCH_ENABLED=true: needs candidate consent and Legal approval.
# Pictures are compared in memory and never stored; only scores are kept. Never ends or blocks a screening.
# ---------------------------------------------------------------------------------------------
def _face_match() -> Any:
    fm = current().face_match
    if fm is None:
        raise HTTPException(404, "face match is not switched on")
    return fm


async def _read_capped(request: Request, limit: int, what: str, allow_empty: bool = False) -> bytes:
    """The request body, read in pieces and refused as soon as it passes `limit`: a chunked upload with no Content-Length cannot
    make the server hold more than that. An empty body is refused (400) unless the caller wants to answer it itself."""
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > limit:
        raise HTTPException(413, "%s too large" % what)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            raise HTTPException(413, "%s too large" % what)
    if not data and not allow_empty:
        raise HTTPException(400, "%s missing" % what)
    return bytes(data)


async def _picture(request: Request) -> bytes:
    from .face_check import MAX_PICTURE_BYTES
    return await _read_capped(request, MAX_PICTURE_BYTES, "picture")


MAX_PARALLEL_COMPARES = 6  # same-person and voice checks running at once in this process; the rest are told to try again, not queued
_COMPARE_SLOTS = threading.BoundedSemaphore(MAX_PARALLEL_COMPARES)


def _compare(matcher: Any, first: bytes, second: bytes) -> Dict[str, Any]:
    """Run a match; a failing AI service or model is a plain 503, never a 500 with its details. If a slow AI service has filled all the
    slots, answer 503 at once instead of tying up another worker thread (answers and events must keep working)."""
    if not _COMPARE_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "the check is busy, it will be tried again")
    try:
        return matcher.match(first, second)
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger("screenkit").warning("Same-person check failed (%s)", type(exc).__name__)
        raise HTTPException(503, "the check is not available right now")
    finally:
        _COMPARE_SLOTS.release()


FACE_CONSENT_VERSION = "face-v2"  # changes whenever the consent text in the setup check changes (v2 added the optional ID photo)
MIN_SECONDS_BETWEEN_CHECKS = 3.0  # a browser sends one picture every FACE_CHECK_SECONDS (5 or more)
REFERENCE_RETRY_SECONDS = 1.0
ID_PHOTO_SECONDS = 10.0
MAX_REFERENCE_ATTEMPTS = 10


def _setup_locked(s: Dict[str, Any]) -> bool:
    """True once the candidate has submitted the setup check or any round has started (the knowledge questions count): from then on a
    stored reference photo cannot be replaced."""
    return bool(s.get("setup")) or session_status(s) not in ("invited", "opened")


def _identity_open(session_id: str, key: str, gap: Optional[float] = None) -> Dict[str, Any]:
    """The identity checks only run while the screening is running, and not faster than a real browser sends them."""
    s = _peek(session_id)
    if session_status(s) in ("completed", "ended"):  # not the interview phase: the coding round comes after the spoken questions
        for refs in (current().face_refs,):  # nothing is kept once it is over
            if refs is not None:
                refs.drop(session_id)
        raise HTTPException(409, "the screening has ended")
    now = time.time()
    last = current().identity_last  # in memory on the server: a read-only peek of the session is a copy, so state kept there would be lost
    gap = MIN_SECONDS_BETWEEN_CHECKS if gap is None else gap
    if now - last.get((session_id, key), 0.0) < gap:
        raise HTTPException(429, "too many checks, wait a few seconds")
    last[(session_id, key)] = now
    while len(last) > 5000:
        last.pop(next(iter(last)))
    return s


FACE_MISMATCH_WARNING = ("Please make sure only you are in front of the camera. Your camera picture did not look like your "
                         "setup photo; a person will review it. You can carry on.")


def _session_seconds(s: Dict[str, Any]) -> float:
    return max(0.0, time.time() - s.get("started_at", time.time()))


def _identity(s: Dict[str, Any]) -> Dict[str, Any]:
    from .face_check import new_identity
    if not s.get("identity"):
        s["identity"] = new_identity()
    return s["identity"]


@router.put("/sessions/{session_id}/identity/reference")
async def identity_reference(session_id: str, request: Request, consent: bool = False) -> Dict[str, Any]:
    """The reference photo, taken at the setup check after the candidate agreed. Checked for a usable face."""
    _face_match()
    if not consent:
        raise HTTPException(422, "the candidate must agree to the face check first")
    data = await _picture(request)
    return await run_in_threadpool(_store_reference, session_id, data)


def _store_reference(session_id: str, data: bytes) -> Dict[str, Any]:
    s0 = _identity_open(session_id, "reference", gap=REFERENCE_RETRY_SECONDS)  # unknown session: 404 before any model work
    _require_consent(s0)  # the photo is personal data: the candidate must have agreed first
    if current().face_refs.has(session_id) and _setup_locked(s0):
        raise HTTPException(409, "the reference photo cannot be replaced once the screening has started")
    if (s0.get("identity") or {}).get("reference_attempts", 0) >= MAX_REFERENCE_ATTEMPTS:
        raise HTTPException(429, "too many attempts")
    result = _compare(_face_match(), data, data)
    if result.get("score") is None:
        raise HTTPException(422, {"reason": "no_face", "detail": "We could not see your face clearly. Face the camera and try again."})
    s = _session(session_id)
    ident = _identity(s)
    ident["reference_attempts"] = ident.get("reference_attempts", 0) + 1
    if current().face_refs.has(session_id):
        ident["reference_replaced"] = ident.get("reference_replaced", 0) + 1  # a retake before the start is recorded
    current().face_refs.set(session_id, data)
    _identity(s).update(model=result.get("model"), reference_at=time.time(), consent=True, consent_version=FACE_CONSENT_VERSION,
                        withdrawn_at=None)
    return {"ok": True}


@router.delete("/sessions/{session_id}/identity/reference")
async def identity_withdraw(session_id: str) -> Dict[str, Any]:
    """The candidate takes back their consent: the reference photo is dropped now, whatever has happened so far. Later checks have
    nothing to compare with and do nothing. Scores already recorded stay for the reviewer, who is told it was withdrawn."""
    return await run_in_threadpool(_withdraw_reference, session_id)


def _withdraw_reference(session_id: str) -> Dict[str, Any]:
    _peek(session_id)  # unknown session: 404
    current().face_refs.drop(session_id)
    s = _session(session_id)
    ident = _identity(s)
    ident.update(consent=False, withdrawn_at=time.time())
    return {"ok": True}


@router.post("/sessions/{session_id}/identity/check")
async def identity_check(session_id: str, request: Request) -> Dict[str, Any]:
    """A camera frame during the screening, compared with the reference photo. A different person is logged only."""
    _face_match()
    data = await _picture(request)
    return await run_in_threadpool(_check_frame, session_id, data)


def _check_frame(session_id: str, data: bytes) -> Dict[str, Any]:
    _identity_open(session_id, "check")
    reference = current().face_refs.get(session_id)
    if reference is None:
        raise HTTPException(409, "no reference photo for this session")
    result = _compare(_face_match(), data, reference)
    from .face_check import record_check
    s = _session(session_id)
    record_check(_identity(s), result)
    if result.get("same_person") is False:
        s["monitor"].record("different_person", _session_seconds(s), 0.0)
    if s["monitor"].ended:
        current().face_refs.drop(session_id)
    # The candidate gets a gentle reminder, never the score. It is not counted and never ends the screening.
    warning = FACE_MISMATCH_WARNING if result.get("same_person") is False else None
    return {"checked": True, "warning": warning}


@router.put("/sessions/{session_id}/identity/id-photo")
async def identity_id_photo(session_id: str, request: Request) -> Dict[str, Any]:
    """An optional ID photo, compared once with the reference photo. The picture is not kept."""
    _face_match()
    data = await _picture(request)
    return await run_in_threadpool(_check_id_photo, session_id, data)


def _check_id_photo(session_id: str, data: bytes) -> Dict[str, Any]:
    _identity_open(session_id, "id_photo", gap=ID_PHOTO_SECONDS)
    reference = current().face_refs.get(session_id)
    if reference is None:
        raise HTTPException(409, "take the reference photo first")
    result = _compare(_face_match(), reference, data)
    s = _session(session_id)
    _identity(s)["id_photo"] = {"same_person": result.get("same_person"), "score": result.get("score"),
                                "reason": result.get("reason"), "t": time.time()}
    if result.get("same_person") is False:
        s["monitor"].record("id_photo_mismatch", _session_seconds(s), 0.0)
    return {"received": True, "face_found": result.get("score") is not None}


class FaceTryIn(BaseModel):
    image_b64: str = Field(max_length=7_000_000)
    reference_b64: str = Field(max_length=7_000_000)


@router.post("/face-match/try", dependencies=RECRUITER)
def face_match_try(body: FaceTryIn) -> Dict[str, Any]:
    """Camera test page: staff try the same-person check on themselves. Not tied to a candidate; nothing is stored."""
    import base64
    import binascii
    fm = _face_match()
    try:
        image, reference = base64.b64decode(body.image_b64, validate=True), base64.b64decode(body.reference_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "pictures must be base64 JPEG or PNG")
    return _compare(fm, image, reference)


# ---------------------------------------------------------------------------------------------
# Voice test page (staff): try the open-source voice (Kokoro), live listening (Silero VAD + faster-whisper) and the
# second-voice check (pyannote) on yourself. Not tied to a candidate; nothing is stored.
# ---------------------------------------------------------------------------------------------
VOICE_TEST_MAX_TEXT = 600
VOICE_TEST_MAX_SECONDS = 120


class VoiceTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=VOICE_TEST_MAX_TEXT)


@router.get("/voice-test/status", dependencies=RECRUITER)
def voice_test_status() -> Dict[str, Any]:
    ctx = current()
    return {"speech": ctx.speech is not None, "listen": ctx.listen is not None, "speakers": ctx.speakers is not None}


@router.post("/voice-test/speech", dependencies=RECRUITER)
def voice_test_plan(body: VoiceTextIn) -> Dict[str, Any]:
    """The text as sentences, with the pause after each and the speed used (as for a question)."""
    try:
        return {"sentences": _speech().plan(body.text)}
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger("screenkit").warning("Voice test plan failed (%s)", type(exc).__name__)
        raise HTTPException(503, "voice unavailable")


@router.post("/voice-test/speech/{index}", dependencies=RECRUITER)
def voice_test_sentence(index: int, body: VoiceTextIn) -> Response:
    speech = _speech()
    try:
        data = speech.sentence_audio(body.text, index)
    except IndexError:
        raise HTTPException(404, "no such sentence")
    except Exception as exc:
        logging.getLogger("screenkit").warning("Voice test failed (%s)", type(exc).__name__)
        raise HTTPException(503, "voice unavailable")
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.get("/voice-test/clip/{name}", dependencies=RECRUITER)
def voice_test_clip(name: str) -> Response:
    if not re.fullmatch(r"[a-z_]{2,30}", name):
        raise HTTPException(404, "no such clip")
    try:
        data = _speech().clip(name)
    except HTTPException:
        raise
    except KeyError:
        raise HTTPException(404, "no such clip")
    except Exception as exc:
        logging.getLogger("screenkit").warning("Voice test clip failed (%s)", type(exc).__name__)
        raise HTTPException(503, "voice unavailable")
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/voice-test/speakers", dependencies=RECRUITER)
async def voice_test_speakers(request: Request) -> Dict[str, Any]:
    """How many voices are in a short recording (raw body: webm, wav...). The recording is not kept."""
    ctx = current()
    if ctx.speakers is None:
        raise HTTPException(404, "the second-voice check is not switched on")
    data = await _read_capped(request, MAX_AUDIO_BYTES, "audio")
    started = time.monotonic()
    try:
        if hasattr(ctx.speakers, "details"):
            out = dict(await run_in_threadpool(ctx.speakers.details, data))
        else:
            out = {"speakers": await run_in_threadpool(ctx.speakers.count, data)}
    except Exception as exc:
        logging.getLogger("screenkit").warning("Voice test speaker check failed (%s)", type(exc).__name__)
        raise HTTPException(503, "second-voice check failed")
    out["seconds"] = round(time.monotonic() - started, 1)
    return out


def _ws_staff_allowed(ctx: Any, websocket: WebSocket) -> Optional[str]:
    """A WebSocket gets no HTTP middleware or dependencies: check the sign-in cookie and role here, and the Origin
    (a cross-site page must not open a WebSocket with a staff member's cookie). Returns who the staff member is, or None when refused."""
    from urllib.parse import urlparse
    from .context import begin_request, finish, reset
    if ctx.demo or ctx.config.auth_disabled:
        return "staff"
    origin = websocket.headers.get("origin")
    if origin:
        allowed = {ctx.config.frontend_url.rstrip("/"), "%s://%s" % (urlparse(origin).scheme, websocket.headers.get("host", ""))}
        if origin.rstrip("/") not in allowed:
            return None
    unit, tokens = begin_request(ctx)
    ok = False
    try:
        user = ctx.auth.session_user(websocket.cookies.get(SESSION_COOKIE))
        ok = True
        if user is None or user.role not in ("admin", "recruiter") or user.must_change_password:
            return None
        if ctx.auth.mfa_required_for(user) and not user.totp_enabled:
            return None
        return str(getattr(user, "id", None) or getattr(user, "email", None) or "staff")
    finally:
        try:
            finish(unit, ok)
        finally:
            reset(tokens)


@router.websocket("/voice-test/listen")
async def voice_test_listen(websocket: WebSocket, max_seconds: int = 60) -> None:
    """Live listening on yourself: the same stream and end-of-answer rules as a candidate's answer. Staff only."""
    ctx = _ws_context(websocket)
    if ctx.listen is None:
        await websocket.close(code=4404)
        return
    who = await run_in_threadpool(_ws_staff_allowed, ctx, websocket)
    if not who:
        await websocket.close(code=4401)
        return
    key = ("staff", who, uuid.uuid4().hex)
    mine = sum(1 for k in ctx.listening if k[0] == "staff" and k[1] == who)
    staff_total = sum(1 for k in ctx.listening if k[0] == "staff")
    # A recruiter may have two sockets open, and staff together at most half of the server's, so testing the voice can never
    # use up the slots that candidates' live answers need.
    if len(ctx.listening) >= MAX_LISTENING_SOCKETS or mine >= 2 or staff_total >= max(1, MAX_LISTENING_SOCKETS // 2):
        await websocket.close(code=4429)
        return
    ctx.listening.add(key)
    try:
        await websocket.accept()
        started = time.monotonic()
        try:
            reason, _ = await ctx.listen.relay(websocket, float(max(5, min(VOICE_TEST_MAX_SECONDS, max_seconds))))
        except Exception as exc:
            logging.getLogger("screenkit").warning("Voice test listening failed (%s)", type(exc).__name__)
            reason = "error"
            try:
                await websocket.close(code=1011)
            except Exception:
                pass
    finally:
        ctx.listening.discard(key)
    logging.getLogger("screenkit").info("voice test listen -> %s after %.1f s", reason, time.monotonic() - started)
