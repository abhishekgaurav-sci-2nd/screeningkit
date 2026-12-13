"""Per-request context: which store this request uses (production or the demo sandbox), and the unit of work.

Sessions are live objects with timers. For each request the unit of work:
  1. takes an in-process lock for the session and SELECT ... FOR UPDATE on its row (PostgreSQL), so two requests
     for the same session never change it at the same time, in this process or in another one;
  2. rebuilds the live objects from the stored JSON;
  3. after the endpoint finishes, saves the JSON again if anything changed (and rolls back on a server error).
Reads for dashboards use `peek`, which never takes a lock.
"""
from __future__ import annotations

import json
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple

from sqlalchemy import select

from .config import Config
from .core.invites import InviteService
from .core.runner import CodeRunner
from ai.answer_scoring.scorer import Scorer
from .core.serialize import state_from_json, state_to_json
from .core.settings import Settings
from .core.status import session_status
from .db import SessionRow, Store
from .media import LocalMedia


class SessionLocks:
    """One lock per session id, for requests inside this process."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: Dict[str, threading.Lock] = {}

    def acquire(self, session_id: str, timeout: float = 30.0) -> threading.Lock:
        with self._guard:
            if len(self._locks) > 5000:  # forget locks nobody holds
                self._locks = {k: v for k, v in self._locks.items() if v.locked()}
            lock = self._locks.setdefault(session_id, threading.Lock())
        if not lock.acquire(timeout=timeout):
            raise TimeoutError("session is busy")
        return lock


@dataclass
class AppContext:
    name: str  # "prod" or "demo"
    store: Store
    invites: InviteService
    media: LocalMedia
    runner: CodeRunner
    scorer: Scorer
    defaults: Settings
    config: Config
    locks: SessionLocks = field(default_factory=SessionLocks)
    auth: Any = None  # AuthService (staff accounts)
    login_throttle: Any = None  # per-address limit on sign-in attempts
    heavy_throttle: Any = None  # per-address limit on expensive public actions (the demo sandbox)
    mailer: Any = None  # sends the invitation and reminder emails (a switched-off one when email is not set up)
    voice: Any = None  # reads the questions aloud with Amazon Polly (None when the browser voice is used)
    transcriber: Any = None  # fills in answers the browser could not hear (None unless TRANSCRIBE_ENABLED)
    writer: Any = None  # writes the questions in adaptive mode with an AI model (None when Bedrock is not set up)
    speech: Any = None  # open-source voice (Kokoro), sentence by sentence (None: browser or Polly voice)
    listen: Any = None  # open-source listening (Silero VAD + faster-whisper) over a WebSocket (None: browser recognition)
    # Run ONE backend process. The next few fields (listening sockets, identity throttles, setup photos, live words) and the per-session
    # locks live in this process's memory. Session data itself is safe across processes (a database row lock), but a photo or a listening
    # connection held by one process is not seen by another: with two, a candidate could be refused "photo required" or lose spoken words.
    listening: set = field(default_factory=set)  # (session, turn) pairs with an open listening socket
    identity_last: Dict[Tuple[str, str], float] = field(default_factory=dict)  # (session, kind) -> when the last identity check ran
    face_match: Any = None  # same-person check (ai/face_match; None unless FACE_MATCH_ENABLED: needs consent + Legal)
    face_refs: Any = None  # reference photos by session, in memory only (face_check.ReferencePhotos)
    voice_checks: set = field(default_factory=set)  # (session, turn) pairs whose background voice checks are running
    voice_checks_lock: Any = field(default_factory=threading.Lock)
    speakers: Any = None  # second-speaker check on saved answers (pyannote; None unless switched on)
    live_transcripts: Dict[Tuple[str, int], str] = field(default_factory=dict)  # (session, turn) -> words heard by Whisper
    session_parts: Dict[str, Tuple[int, Dict[str, Any]]] = field(default_factory=dict)  # session -> (saved version, what the dashboard shows about it)
    session_parts_lock: Any = field(default_factory=threading.Lock)

    @property
    def demo(self) -> bool:
        return self.name == "demo"

    def audit(self, action: str, target: Optional[str] = None, detail: Optional[Dict[str, Any]] = None) -> None:
        self.store.audit(current_actor(), action, target, detail)


_ctx: ContextVar[Optional[AppContext]] = ContextVar("screenkit_ctx", default=None)
_uow: ContextVar[Optional["UnitOfWork"]] = ContextVar("screenkit_uow", default=None)


def current() -> AppContext:
    ctx = _ctx.get()
    if ctx is None:
        raise RuntimeError("no application context for this request")
    return ctx


def set_actor(actor: str) -> None:
    """Who is acting, for the audit log. Kept on the unit of work: a dependency and its endpoint run in different
    threads, so a request-scoped variable set in one would not be seen in the other."""
    unit = _uow.get()
    if unit is not None:
        unit.actor = actor


def current_actor() -> str:
    unit = _uow.get()
    return unit.actor if unit is not None else "system"


class UnitOfWork:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._db = None
        self._loaded: Dict[str, Any] = {}  # session id -> (state, row)
        self._new: Dict[str, Any] = {}  # session id -> (state, invitation id, role id)
        self._locks: List[threading.Lock] = []
        self.actor = "anonymous"

    def _database(self):
        if self._db is None:
            self._db = self.ctx.store.sessionmaker()
            self._db.begin()
        return self._db

    # ---- reading and changing sessions ------------------------------------------------------
    def load(self, sid: str) -> Optional[Dict[str, Any]]:
        """The live session, locked for this request. None when it does not exist."""
        if sid in self._new:
            return self._new[sid][0]
        if sid in self._loaded:
            return self._loaded[sid][0]
        self._locks.append(self.ctx.locks.acquire(sid))
        row = self._database().execute(select(SessionRow).where(SessionRow.id == sid).with_for_update()).scalar_one_or_none()
        if row is None:
            self._locks.pop().release()
            return None
        state = state_from_json(row.state, self.ctx.runner, self.ctx.writer)
        self._loaded[sid] = (state, row)
        return state

    def peek(self, sid: str) -> Optional[Dict[str, Any]]:
        """The session for reading only: no lock, nothing saved."""
        if sid in self._new:
            return self._new[sid][0]
        if sid in self._loaded:
            return self._loaded[sid][0]
        raw = self.ctx.store.read_session(sid)
        return None if raw is None else state_from_json(raw, self.ctx.runner, self.ctx.writer)

    def create(self, sid: str, state: Dict[str, Any]) -> None:
        self._new[sid] = (state, state["invitation_id"], state["role_id"])

    # ---- finishing ---------------------------------------------------------------------------
    def commit(self) -> None:
        if not self._loaded and not self._new:
            return
        db = self._database()
        now = time.time()
        for sid, (state, row) in self._loaded.items():
            if row is None:
                continue
            doc = json.loads(json.dumps(state_to_json(state)))  # plain JSON, so it compares equal to what was stored
            if doc != row.state:  # skip the write when nothing changed (most reads)
                row.state = doc
                row.status = session_status(state)
                row.version += 1
                row.updated_at = now
        for sid, (state, invitation_id, role_id) in self._new.items():
            db.add(SessionRow(id=sid, invitation_id=invitation_id, role_id=role_id, status=session_status(state),
                              state=state_to_json(state), version=1, created_at=now, updated_at=now))
        db.commit()
        self._new.clear()  # the new sessions are saved now: a second commit in the same request inserts nothing
        # Locks: the database row locks (SELECT ... FOR UPDATE) end with db.commit() above, but the in-process per-session locks taken by load()
        # are only released in release(), which finish() calls after this. So nothing that needs the lock may happen after finish().

    def rollback(self) -> None:
        if self._db is not None:
            self._db.rollback()

    def release(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None
        while self._locks:
            self._locks.pop().release()
        self._loaded.clear()
        self._new.clear()


def begin_request(ctx: AppContext):
    """Called by the middleware, on the event loop. Returns the unit of work and the tokens to undo later."""
    unit = UnitOfWork(ctx)
    return unit, (_ctx.set(ctx), _uow.set(unit))


def finish(unit: UnitOfWork, ok: bool) -> None:
    """Save (or roll back) and release locks. Does database work, so call it off the event loop."""
    try:
        if ok:
            unit.commit()
        else:
            unit.rollback()
    finally:
        unit.release()


def reset(tokens) -> None:
    _ctx.reset(tokens[0])
    _uow.reset(tokens[1])


def uow() -> UnitOfWork:
    u = _uow.get()
    if u is None:
        raise RuntimeError("no unit of work for this request")
    return u


# ---- Dict-like views the endpoints use (they read like the old in-memory dictionaries) --------
class RolesView:
    def get(self, role_id: str) -> Optional[Dict[str, Any]]:
        return current().store.get_role(role_id)

    def __getitem__(self, role_id: str) -> Dict[str, Any]:
        role = self.get(role_id)
        if role is None:
            raise KeyError(role_id)
        return role

    def __setitem__(self, role_id: str, role: Dict[str, Any]) -> None:
        current().store.add_role(role)

    def items(self):
        return [(r["id"], r) for r in current().store.list_roles()]

    def __len__(self) -> int:
        return len(current().store.list_roles())


class SessionsView:
    def get(self, sid: Optional[str]) -> Optional[Dict[str, Any]]:
        return uow().load(sid) if sid else None

    def peek(self, sid: Optional[str]) -> Optional[Dict[str, Any]]:
        return uow().peek(sid) if sid else None

    def __getitem__(self, sid: str) -> Dict[str, Any]:
        s = self.get(sid)
        if s is None:
            raise KeyError(sid)
        return s

    def __setitem__(self, sid: str, state: Dict[str, Any]) -> None:
        uow().create(sid, state)


ROLES = RolesView()
SESSIONS = SessionsView()
