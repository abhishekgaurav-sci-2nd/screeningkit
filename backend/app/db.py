"""Database tables and access (PostgreSQL in production, SQLite for development, tests and the demo sandbox).

Schema changes go through Alembic migrations (backend/migrations). `create_schema=True` is only for tests and the
demo sandbox, where the database is thrown away.
"""
from __future__ import annotations

import os
import time
import uuid
from dataclasses import replace
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import (JSON, Boolean, Float, ForeignKey, Integer, String, Text, create_engine, delete, event, func, select,
                        text, update)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import normalize_db_url
from .core.invites import Invitation
from .core.coding import CodingProblem
from .core.questions import Question, normal_type
from .core.serialize import settings_from_dict, settings_to_dict
from .core.settings import PLAN_FIELDS, PLAN_VERSION, Settings

JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class ClientRow(Base):
    __tablename__ = "clients"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")  # active or inactive
    created_at: Mapped[float] = mapped_column(Float)


class ClientRoundRow(Base):
    """A round in a client's hiring process. A removed round stays (inactive) so the candidates who reached it stay counted."""
    __tablename__ = "client_rounds"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    position: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))


class JourneyMarkRow(Base):
    """The result marked for one invitation (a candidate for one role) at one round of the client's process."""
    __tablename__ = "journey_marks"
    invitation_id: Mapped[str] = mapped_column(ForeignKey("invitations.id"), primary_key=True)
    round_id: Mapped[str] = mapped_column(ForeignKey("client_rounds.id"), primary_key=True)
    result: Mapped[str] = mapped_column(String(20))
    when_at: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # the date and time, when the round is scheduled
    updated_at: Mapped[float] = mapped_column(Float)


class CandidateRow(Base):
    """A person we screen. The email (lower case) is the unique key: one record per email, however many requirements they are on."""
    __tablename__ = "candidates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100), default="", server_default="")
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(30), default="", server_default="")
    skills: Mapped[Any] = mapped_column(JsonType, default=list, server_default=text("'[]'"))  # technologies read from the resume (for the reviewer)
    resume_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # the file name shown to staff
    resume_key: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)  # where the file is kept (private storage)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class RoleRow(Base):
    __tablename__ = "roles"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    skills: Mapped[Any] = mapped_column(JsonType)  # the primary skills (about 70% of the questions)
    secondary_skills: Mapped[Any] = mapped_column(JsonType, default=list, server_default=text("'[]'"))  # optional (about 30%)
    client_id: Mapped[Optional[str]] = mapped_column(ForeignKey("clients.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")  # open or closed
    client_req_number: Mapped[str] = mapped_column(String(60), default="", server_default="")  # the client's own reference, optional
    level: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    cluster: Mapped[str] = mapped_column(String(40), default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, default="")  # the hiring manager's notes
    job_description: Mapped[str] = mapped_column(Text, default="", server_default="")  # required for new roles; adaptive interviews are written from it
    settings: Mapped[Any] = mapped_column(JsonType)
    created_at: Mapped[float] = mapped_column(Float)


class QuestionRow(Base):
    """The question bank. Rubric, options and answer are small lists, stored as JSON next to the searchable columns."""
    __tablename__ = "questions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    type: Mapped[str] = mapped_column(String(12), index=True)
    skill: Mapped[str] = mapped_column(String(40), index=True)
    cluster: Mapped[str] = mapped_column(String(40), default="", server_default="")
    level: Mapped[int] = mapped_column(Integer, index=True)
    text: Mapped[str] = mapped_column(Text)
    rubric: Mapped[Any] = mapped_column(JsonType)
    options: Mapped[Any] = mapped_column(JsonType)
    answer: Mapped[Any] = mapped_column(JsonType)
    minutes: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    status: Mapped[str] = mapped_column(String(12), index=True, default="approved", server_default="approved")
    source: Mapped[str] = mapped_column(String(20), default="import", server_default="import")  # seed, import
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class CodingProblemRow(Base):
    """A coding question in the bank. Tests are lists of (input, expected output) pairs stored as JSON."""
    __tablename__ = "coding_problems"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    prompt: Mapped[str] = mapped_column(Text)
    skill: Mapped[str] = mapped_column(String(40), index=True)
    level: Mapped[int] = mapped_column(Integer, index=True)
    visible: Mapped[Any] = mapped_column(JsonType)
    hidden: Mapped[Any] = mapped_column(JsonType)
    status: Mapped[str] = mapped_column(String(12), index=True, default="approved", server_default="approved")
    source: Mapped[str] = mapped_column(String(20), default="import", server_default="import")  # seed, import
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class InvitationRow(Base):
    __tablename__ = "invitations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id"), index=True)
    candidate_name: Mapped[str] = mapped_column(String(200))
    candidate_email: Mapped[str] = mapped_column(String(320), index=True)
    slot_start: Mapped[float] = mapped_column(Float, index=True)
    expires_at: Mapped[float] = mapped_column(Float)
    extra_time_pct: Mapped[int] = mapped_column(Integer, default=0)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    session_id: Mapped[Optional[str]] = mapped_column(String(32), unique=True, nullable=True)
    created_at: Mapped[float] = mapped_column(Float)
    skills: Mapped[Any] = mapped_column(JsonType, default=list, server_default=text("'[]'"))  # the candidate's own skills; empty means the role's
    reminders: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))  # reminder emails sent (bit 1: 24 hours, bit 2: 1 hour)
    interview_mode: Mapped[str] = mapped_column(String(10), default="bank", server_default=text("'bank'"))  # chosen when inviting
    invite_sent_at: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # when the invitation email was sent
    open_link: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # a 24-hour test link, not a scheduled slot
    candidate_id: Mapped[Optional[str]] = mapped_column(ForeignKey("candidates.id"), nullable=True, index=True)


class SessionRow(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invitation_id: Mapped[str] = mapped_column(ForeignKey("invitations.id"), unique=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    state: Mapped[Any] = mapped_column(JsonType)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)


class AuditRow(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[float] = mapped_column(Float, index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(80), index=True)
    target: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    detail: Mapped[Any] = mapped_column(JsonType)


class AppSettingRow(Base):
    """A platform setting changed on the Admin screen. Anything not here uses the default in the code."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[Any] = mapped_column(JsonType)
    updated_by: Mapped[str] = mapped_column(String(200), default="", server_default="")
    updated_at: Mapped[float] = mapped_column(Float)


class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # admin, recruiter or sme
    password_hash: Mapped[str] = mapped_column(String(255))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[float] = mapped_column(Float, default=0.0)
    totp_secret_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_counter: Mapped[int] = mapped_column(Integer, default=-1)
    created_at: Mapped[float] = mapped_column(Float)
    password_changed_at: Mapped[float] = mapped_column(Float, default=0.0)
    last_login_at: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class AuthSessionRow(Base):
    """A staff sign-in. The id is the SHA-256 of the cookie token, so a database leak cannot be used to sign in."""
    __tablename__ = "auth_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float, index=True)
    last_seen_at: Mapped[float] = mapped_column(Float)
    ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)


def make_engine(url: str) -> Engine:
    url = normalize_db_url(url)
    if url.startswith("sqlite"):
        path = url.split("///", 1)[-1]
        if path and path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _pragmas(conn, _):  # WAL lets readers and one writer work together
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()
        return engine
    # One request keeps a connection from when it takes the session lock until its changes are saved, so the pool must be at least as big as the
    # number of requests in flight. PostgreSQL's own limit (max_connections, 100 by default) must stay above pool_size + max_overflow.
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800, pool_timeout=30,
                         pool_size=int(os.environ.get("DB_POOL_SIZE", "30")), max_overflow=int(os.environ.get("DB_MAX_OVERFLOW", "30")))


class Store:
    def __init__(self, url: str, create_schema: bool = False) -> None:
        self.url = normalize_db_url(url)
        self.engine = make_engine(self.url)
        self.sessionmaker = sessionmaker(self.engine, expire_on_commit=False)
        if create_schema:
            Base.metadata.create_all(self.engine)
            self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        """Development and demo databases are created straight from the models, so after an update a file made by an
        older version lacks the new columns. Add them (with their defaults) instead of failing. Production never does
        this: it uses Alembic migrations."""
        from sqlalchemy import inspect
        insp = inspect(self.engine)
        with self.engine.begin() as conn:
            for table in Base.metadata.sorted_tables:
                if not insp.has_table(table.name):
                    continue
                have = {c["name"] for c in insp.get_columns(table.name)}
                for col in table.columns:
                    if col.name in have:
                        continue
                    default = col.server_default.arg if col.server_default is not None else None
                    if not col.nullable and default is None:
                        raise RuntimeError("Cannot upgrade %s: new column %s has no default. Delete the development database file." % (table.name, col.name))
                    ddl = "ALTER TABLE %s ADD COLUMN %s %s" % (table.name, col.name, col.type.compile(self.engine.dialect))
                    if default is not None:
                        ddl += " DEFAULT %s" % (getattr(default, "text", default) if not isinstance(default, str) else "'%s'" % default)
                    if not col.nullable:
                        ddl += " NOT NULL"
                    conn.exec_driver_sql(ddl)

    @property
    def dialect(self) -> str:
        return self.engine.dialect.name

    def ping(self) -> bool:
        try:
            with self.engine.connect() as c:
                c.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def schema_ready(self) -> bool:
        """True when the tables exist. Production runs `alembic upgrade head` first."""
        try:
            with self.sessionmaker() as db:
                db.execute(select(RoleRow.id).limit(1))
            return True
        except Exception:
            return False

    def drop_all(self) -> None:
        """Removes every table. For tests only."""
        Base.metadata.drop_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()

    # ---- roles -----------------------------------------------------------------------------
    @staticmethod
    def _role_dict(r: RoleRow) -> Dict[str, Any]:
        saved = dict(r.settings or {})
        overrides = saved.pop("_overrides", {})  # what the role set itself (kept next to its settings)
        settings = settings_from_dict(saved)
        if (r.settings or {}).get("plan_version", 1) < PLAN_VERSION:  # a role saved under an older test plan gets the current numbers
            current = Settings()
            settings = replace(settings, plan_version=PLAN_VERSION, **{f: getattr(current, f) for f in PLAN_FIELDS})
        return {"id": r.id, "title": r.title, "skills": list(r.skills), "secondary_skills": list(r.secondary_skills or []),
                "client_id": r.client_id, "status": r.status or "open", "client_req_number": r.client_req_number or "", "notes": r.notes, "job_description": r.job_description or "",
                "level": r.level, "cluster": r.cluster, "settings": settings, "overrides": overrides, "created_at": r.created_at}

    def add_role(self, role: Dict[str, Any]) -> None:
        with self.sessionmaker.begin() as db:
            db.add(RoleRow(id=role["id"], title=role["title"], skills=list(role["skills"]), notes=role.get("notes", ""),
                           secondary_skills=list(role.get("secondary_skills", [])), client_id=role.get("client_id"),
                           client_req_number=role.get("client_req_number", ""), status=role.get("status", "open"),
                           job_description=role.get("job_description", ""),
                           level=int(role.get("level", 3)), cluster=role.get("cluster", ""),
                           settings={**settings_to_dict(role["settings"]), "_overrides": role.get("overrides") or {}}, created_at=time.time()))

    def update_role(self, role_id: str, role: Dict[str, Any]) -> bool:
        """Change a role. Sessions that already started keep the settings they were given."""
        with self.sessionmaker.begin() as db:
            row = db.get(RoleRow, role_id)
            if row is None:
                return False
            row.title, row.skills, row.notes = role["title"], list(role["skills"]), role.get("notes", "")
            row.job_description = role.get("job_description", row.job_description)
            row.secondary_skills = list(role.get("secondary_skills", row.secondary_skills or []))
            row.client_id = role.get("client_id", row.client_id)
            row.client_req_number = role.get("client_req_number", row.client_req_number)
            row.status = role.get("status", row.status)
            row.level, row.cluster = int(role.get("level", row.level)), role.get("cluster", row.cluster)
            row.settings = {**settings_to_dict(role["settings"]), "_overrides": role.get("overrides") or {}}
            return True

    def get_role(self, role_id: str) -> Optional[Dict[str, Any]]:
        with self.sessionmaker() as db:
            r = db.get(RoleRow, role_id)
            return self._role_dict(r) if r else None

    def list_roles(self) -> List[Dict[str, Any]]:
        with self.sessionmaker() as db:
            return [self._role_dict(r) for r in db.scalars(select(RoleRow).order_by(RoleRow.created_at))]

    # ---- clients ---------------------------------------------------------------------------
    @staticmethod
    def _client_dict(r: ClientRow) -> Dict[str, Any]:
        return {"id": r.id, "name": r.name, "email": r.email, "status": r.status, "created_at": r.created_at}

    def list_clients(self) -> List[Dict[str, Any]]:
        with self.sessionmaker() as db:
            return [self._client_dict(r) for r in db.scalars(select(ClientRow).order_by(func.lower(ClientRow.name)))]

    def get_client(self, client_id: str) -> Optional[Dict[str, Any]]:
        with self.sessionmaker() as db:
            r = db.get(ClientRow, client_id)
            return self._client_dict(r) if r else None

    def add_client(self, client: Dict[str, Any]) -> None:
        with self.sessionmaker.begin() as db:
            db.add(ClientRow(id=client["id"], name=client["name"], email=client["email"], status=client["status"], created_at=time.time()))

    def update_client(self, client_id: str, name: str, email: str, status: str) -> bool:
        with self.sessionmaker.begin() as db:
            row = db.get(ClientRow, client_id)
            if row is None:
                return False
            row.name, row.email, row.status = name, email, status
            return True

    def delete_client(self, client_id: str) -> bool:
        with self.sessionmaker.begin() as db:
            row = db.get(ClientRow, client_id)
            if row is None:
                return False
            db.delete(row)
            return True

    def roles_per_client(self) -> Dict[str, int]:
        with self.sessionmaker() as db:
            rows = db.execute(select(RoleRow.client_id, func.count()).where(RoleRow.client_id.is_not(None)).group_by(RoleRow.client_id))
            return {cid: n for cid, n in rows}

    def map_roles_without_client(self, client_id: str) -> int:
        """Give every role that has no client to `client_id`. Returns how many roles changed."""
        with self.sessionmaker.begin() as db:
            return db.execute(update(RoleRow).where(RoleRow.client_id.is_(None)).values(client_id=client_id)).rowcount

    def roles_without_client(self) -> int:
        with self.sessionmaker() as db:
            return db.scalar(select(func.count()).select_from(RoleRow).where(RoleRow.client_id.is_(None))) or 0

    # ---- candidates ------------------------------------------------------------------------
    @staticmethod
    def _candidate_dict(r: CandidateRow) -> Dict[str, Any]:
        return {"id": r.id, "first_name": r.first_name, "last_name": r.last_name or "", "email": r.email, "phone": r.phone or "",
                "skills": list(r.skills or []), "resume_name": r.resume_name, "resume_key": r.resume_key, "created_at": r.created_at, "updated_at": r.updated_at}

    def list_candidate_rows(self) -> List[Dict[str, Any]]:
        with self.sessionmaker() as db:
            return [self._candidate_dict(r) for r in db.scalars(select(CandidateRow))]

    def get_candidate(self, candidate_id: str) -> Optional[Dict[str, Any]]:
        with self.sessionmaker() as db:
            r = db.get(CandidateRow, candidate_id)
            return self._candidate_dict(r) if r else None

    def candidate_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with self.sessionmaker() as db:
            r = db.scalar(select(CandidateRow).where(CandidateRow.email == email.strip().lower()))
            return self._candidate_dict(r) if r else None

    def add_candidate(self, first: str, last: str, email: str, phone: str, skills: Optional[List[str]] = None) -> Dict[str, Any]:
        now = time.time()
        row = CandidateRow(id=uuid.uuid4().hex, first_name=first, last_name=last, email=email.strip().lower(), phone=phone,
                           skills=list(skills or []), created_at=now, updated_at=now)
        with self.sessionmaker.begin() as db:
            db.add(row)
        return self._candidate_dict(row)

    def update_candidate(self, candidate_id: str, first: str, last: str, email: str, phone: str, skills: Optional[List[str]] = None) -> bool:
        with self.sessionmaker.begin() as db:
            r = db.get(CandidateRow, candidate_id)
            if r is None:
                return False
            r.first_name, r.last_name, r.email, r.phone, r.updated_at = first, last, email.strip().lower(), phone, time.time()
            if skills is not None:
                r.skills = list(skills)
            return True

    def set_candidate_resume(self, candidate_id: str, name: Optional[str], key: Optional[str]) -> bool:
        with self.sessionmaker.begin() as db:
            r = db.get(CandidateRow, candidate_id)
            if r is None:
                return False
            r.resume_name, r.resume_key, r.updated_at = name, key, time.time()
            return True

    def delete_candidate_if_unreferenced(self, candidate_id: str) -> Optional[str]:
        """Remove the candidate record when no invitation refers to it any more. Returns the resume key to delete ("" when there was none),
        or None when the record was kept."""
        with self.sessionmaker.begin() as db:
            r = db.get(CandidateRow, candidate_id)
            if r is None or db.scalar(select(func.count()).select_from(InvitationRow).where(InvitationRow.candidate_id == candidate_id)):
                return None
            key = r.resume_key or ""
            db.delete(r)
            return key

    def delete_stale_candidates(self, older_than: float) -> List[str]:
        """Candidates nobody has been invited since `older_than` and who were last changed before it: removed (retention).
        Returns their resume keys, so the files can be deleted too."""
        keys: List[str] = []
        with self.sessionmaker.begin() as db:
            used = set(db.scalars(select(InvitationRow.candidate_id).where(InvitationRow.candidate_id.is_not(None))))
            for r in db.scalars(select(CandidateRow).where(CandidateRow.updated_at < older_than)):
                if r.id not in used:
                    if r.resume_key:
                        keys.append(r.resume_key)
                    db.delete(r)
        return keys

    def delete_candidate_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        """Erase a candidate's record and every invitation that has no session yet (a deletion request). Sessions are removed
        separately. Returns {"resume_key", "invitations"} or None when no such candidate."""
        with self.sessionmaker.begin() as db:
            r = db.scalar(select(CandidateRow).where(CandidateRow.email == email.strip().lower()))
            if r is None:
                return None
            gone = db.execute(delete(InvitationRow).where(InvitationRow.candidate_id == r.id, InvitationRow.session_id.is_(None))).rowcount or 0
            left = db.scalar(select(func.count()).select_from(InvitationRow).where(InvitationRow.candidate_id == r.id))
            key = r.resume_key or ""
            if not left:
                db.delete(r)
            return {"resume_key": key, "invitations": gone, "removed": not left}

    def candidate_of_session(self, session_id: str) -> Optional[str]:
        with self.sessionmaker() as db:
            return db.scalar(select(InvitationRow.candidate_id).join(SessionRow, SessionRow.invitation_id == InvitationRow.id).where(SessionRow.id == session_id))

    # ---- the client's rounds and the marks on them -----------------------------------------
    def client_rounds(self, client_id: str) -> List[Dict[str, Any]]:
        """The client's rounds in order, active or not. A client that has none yet gets the default rounds."""
        from .core.pipeline import DEFAULT_ROUNDS
        with self.sessionmaker.begin() as db:
            rows = list(db.scalars(select(ClientRoundRow).where(ClientRoundRow.client_id == client_id).order_by(ClientRoundRow.position)))
            if not rows and db.get(ClientRow, client_id) is not None:
                rows = [ClientRoundRow(id=uuid.uuid4().hex, client_id=client_id, name=n, position=i, active=True) for i, n in enumerate(DEFAULT_ROUNDS)]
                db.add_all(rows)
            return [{"id": r.id, "name": r.name, "position": r.position, "active": bool(r.active)} for r in rows]

    def save_client_rounds(self, client_id: str, rounds: List[Dict[str, Any]]) -> None:
        """`rounds`: the whole list in the wanted order, each {id (absent for a new round), name, active}. A round that is
        missing from the list becomes inactive; rounds are never deleted."""
        with self.sessionmaker.begin() as db:
            existing = {r.id: r for r in db.scalars(select(ClientRoundRow).where(ClientRoundRow.client_id == client_id))}
            seen = set()
            for position, item in enumerate(rounds):
                row = existing.get(item.get("id") or "")
                if row is None:
                    row = ClientRoundRow(id=uuid.uuid4().hex, client_id=client_id, name=item["name"], position=position, active=item["active"])
                    db.add(row)
                row.name, row.position, row.active = item["name"], position, bool(item["active"])
                seen.add(row.id)
            for rid, row in existing.items():
                if rid not in seen:
                    row.active = False
                    row.position = len(rounds) + row.position

    def journey_marks(self, invitation_ids: List[str]) -> Dict[str, Dict[str, Dict[str, Any]]]:
        """invitation id -> round id -> {result, when_at, updated_at}"""
        out: Dict[str, Dict[str, Dict[str, Any]]] = {}
        if not invitation_ids:
            return out
        with self.sessionmaker() as db:
            for m in db.scalars(select(JourneyMarkRow).where(JourneyMarkRow.invitation_id.in_(invitation_ids))):
                out.setdefault(m.invitation_id, {})[m.round_id] = {"result": m.result, "when_at": m.when_at, "updated_at": m.updated_at}
        return out

    def set_journey_mark(self, invitation_id: str, round_id: str, result: Optional[str], when_at: Optional[float]) -> None:
        """Mark a result (and, for a scheduled round, when). `result=None` removes the mark."""
        with self.sessionmaker.begin() as db:
            row = db.get(JourneyMarkRow, (invitation_id, round_id))
            if result is None:
                if row is not None:
                    db.delete(row)
                return
            if row is None:
                db.add(JourneyMarkRow(invitation_id=invitation_id, round_id=round_id, result=result, when_at=when_at, updated_at=time.time()))
            else:
                row.result, row.when_at, row.updated_at = result, when_at, time.time()

    # ---- question bank ---------------------------------------------------------------------
    @staticmethod
    def _question(r: QuestionRow) -> Question:
        return Question(r.id, r.text, r.skill, r.level, tuple(r.rubric), normal_type(r.type), r.cluster, tuple(r.options),
                        tuple(r.answer), r.minutes, r.status)

    def merge_spoken_into_scenario(self) -> int:
        """Questions saved with the old type "spoken" become "scenario" (the two were merged). Returns how many were changed."""
        with self.sessionmaker.begin() as db:
            rows = list(db.scalars(select(QuestionRow).where(QuestionRow.type == "spoken")))
            for r in rows:
                r.type = "scenario"
            return len(rows)

    def questions(self, include_inactive: bool = False) -> List[Question]:
        """All approved questions (or everything with include_inactive), in a stable order."""
        with self.sessionmaker() as db:
            stmt = select(QuestionRow).order_by(QuestionRow.created_at, QuestionRow.id)
            if not include_inactive:
                stmt = stmt.where(QuestionRow.status == "approved")
            return [self._question(r) for r in db.scalars(stmt)]

    def get_question(self, question_id: str) -> Optional[Question]:
        with self.sessionmaker() as db:
            r = db.get(QuestionRow, question_id)
            return self._question(r) if r else None

    def question_times(self) -> Dict[str, Dict[str, float]]:
        """When each question was first uploaded and last changed (epoch seconds), by id."""
        with self.sessionmaker() as db:
            return {i: {"uploaded_at": c, "updated_at": u} for i, c, u in db.execute(select(QuestionRow.id, QuestionRow.created_at, QuestionRow.updated_at))}

    def question_count(self) -> int:
        with self.sessionmaker() as db:
            return db.scalar(select(func.count()).select_from(QuestionRow)) or 0

    def upsert_questions(self, questions: List[Question], source: str = "import", import_mode: bool = False) -> Dict[str, int]:
        """Insert new questions and update existing ones (matched by id) in one transaction.

        import_mode is for files people upload: a new question is saved as a draft; an existing one that the file changes is
        updated and goes back to draft (it needs approving again); one the file leaves as it is stays untouched, status included,
        so importing again after adding more questions never undoes an approval."""
        created = updated = unchanged = 0
        now = time.time()
        with self.sessionmaker.begin() as db:
            for q in questions:
                row = db.get(QuestionRow, q.id)
                fields = dict(type=q.type, skill=q.skill, cluster=q.cluster, level=q.level, text=q.text,
                              rubric=list(q.rubric), options=list(q.options), answer=list(q.answer), minutes=q.minutes,
                              status=q.status, updated_at=now)
                if row is None:
                    if import_mode:
                        fields["status"] = "draft"
                    db.add(QuestionRow(id=q.id, source=source, created_at=now, **fields))
                    created += 1
                else:
                    if import_mode:
                        fields.pop("status")
                        if all(getattr(row, k) == v for k, v in fields.items() if k != "updated_at"):
                            unchanged += 1
                            continue
                        fields["status"] = "draft"
                    for k, v in fields.items():
                        setattr(row, k, v)
                    updated += 1
        return {"created": created, "updated": updated, "unchanged": unchanged}

    def set_questions_status(self, ids: List[str], status: str) -> int:
        """Set the status of many questions at once. Returns how many were changed."""
        now = time.time()
        with self.sessionmaker.begin() as db:
            rows = [r for r in (db.get(QuestionRow, i) for i in dict.fromkeys(ids)) if r is not None]
            for r in rows:
                r.status, r.updated_at = status, now
            return len(rows)

    def set_question_status(self, question_id: str, status: str) -> bool:
        with self.sessionmaker.begin() as db:
            row = db.get(QuestionRow, question_id)
            if row is None:
                return False
            row.status, row.updated_at = status, time.time()
            return True

    def set_question_level(self, question_id: str, level: int) -> bool:
        """Change only the level of a question. Its status stays as it is (an SME's correction does not need approving again)."""
        with self.sessionmaker.begin() as db:
            row = db.get(QuestionRow, question_id)
            if row is None:
                return False
            row.level, row.updated_at = level, time.time()
            return True

    # ---- coding question bank --------------------------------------------------------------
    @staticmethod
    def _problem(r: CodingProblemRow) -> CodingProblem:
        return CodingProblem(r.id, r.title, r.prompt, r.skill, r.level, tuple((i, e) for i, e in r.visible),
                             tuple((i, e) for i, e in r.hidden), r.status)

    def coding_problems(self, include_inactive: bool = False) -> List[CodingProblem]:
        with self.sessionmaker() as db:
            stmt = select(CodingProblemRow).order_by(CodingProblemRow.created_at, CodingProblemRow.id)
            if not include_inactive:
                stmt = stmt.where(CodingProblemRow.status == "approved")
            return [self._problem(r) for r in db.scalars(stmt)]

    def coding_problem_times(self) -> Dict[str, Dict[str, float]]:
        with self.sessionmaker() as db:
            return {i: {"uploaded_at": c, "updated_at": u}
                    for i, c, u in db.execute(select(CodingProblemRow.id, CodingProblemRow.created_at, CodingProblemRow.updated_at))}

    def coding_problem_count(self) -> int:
        with self.sessionmaker() as db:
            return db.scalar(select(func.count()).select_from(CodingProblemRow)) or 0

    def upsert_coding_problems(self, problems: List[CodingProblem], source: str = "import", import_mode: bool = False) -> Dict[str, int]:
        """Same rule as upsert_questions: with import_mode, new ones are drafts, changed ones go back to draft, identical ones stay as they are."""
        created = updated = unchanged = 0
        now = time.time()
        with self.sessionmaker.begin() as db:
            for p in problems:
                row = db.get(CodingProblemRow, p.id)
                fields = dict(title=p.title, prompt=p.prompt, skill=p.skill, level=p.level, visible=[list(t) for t in p.visible],
                              hidden=[list(t) for t in p.hidden], status=p.status, updated_at=now)
                if row is None:
                    if import_mode:
                        fields["status"] = "draft"
                    db.add(CodingProblemRow(id=p.id, source=source, created_at=now, **fields))
                    created += 1
                else:
                    if import_mode:
                        fields.pop("status")
                        if all(getattr(row, k) == v for k, v in fields.items() if k != "updated_at"):
                            unchanged += 1
                            continue
                        fields["status"] = "draft"
                    for k, v in fields.items():
                        setattr(row, k, v)
                    updated += 1
        return {"created": created, "updated": updated, "unchanged": unchanged}

    def set_coding_problems_status(self, ids: List[str], status: str) -> int:
        now = time.time()
        with self.sessionmaker.begin() as db:
            rows = [r for r in (db.get(CodingProblemRow, i) for i in dict.fromkeys(ids)) if r is not None]
            for r in rows:
                r.status, r.updated_at = status, now
            return len(rows)

    def set_coding_problem_level(self, problem_id: str, level: int) -> bool:
        with self.sessionmaker.begin() as db:
            row = db.get(CodingProblemRow, problem_id)
            if row is None:
                return False
            row.level, row.updated_at = level, time.time()
            return True

    def set_coding_problem_status(self, problem_id: str, status: str) -> bool:
        with self.sessionmaker.begin() as db:
            row = db.get(CodingProblemRow, problem_id)
            if row is None:
                return False
            row.status, row.updated_at = status, time.time()
            return True

    # ---- sessions (read only; the unit of work in context.py does the locked writes) --------
    def read_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self.sessionmaker() as db:
            row = db.get(SessionRow, session_id)
            return None if row is None else row.state

    def all_session_states(self) -> Dict[str, Dict[str, Any]]:
        with self.sessionmaker() as db:
            return {r.id: r.state for r in db.scalars(select(SessionRow))}

    def session_versions(self) -> Dict[str, int]:
        """The saved version of every session, without reading their (large) stored data. A session's version goes up each time it is saved."""
        with self.sessionmaker() as db:
            return {r[0]: r[1] for r in db.execute(select(SessionRow.id, SessionRow.version))}

    def session_states_of(self, ids: List[str]) -> Dict[str, Tuple[int, Dict[str, Any]]]:
        """(version, stored data) of just these sessions, read in groups so the query stays small."""
        out: Dict[str, Tuple[int, Dict[str, Any]]] = {}
        with self.sessionmaker() as db:
            for i in range(0, len(ids), 200):
                for r in db.execute(select(SessionRow.id, SessionRow.version, SessionRow.state).where(SessionRow.id.in_(ids[i:i + 200]))):
                    out[r[0]] = (r[1], r[2])
        return out

    def session_exists(self, session_id: str) -> bool:
        with self.sessionmaker() as db:
            return db.get(SessionRow, session_id) is not None

    def session_ages(self) -> List[Dict[str, Any]]:
        """Id, invitation, created time and candidate email of every session (for retention and deletion)."""
        with self.sessionmaker() as db:
            rows = db.execute(select(SessionRow.id, SessionRow.invitation_id, SessionRow.created_at, InvitationRow.candidate_email)
                              .join(InvitationRow, InvitationRow.id == SessionRow.invitation_id))
            return [{"session_id": r[0], "invitation_id": r[1], "created_at": r[2], "email": r[3]} for r in rows]

    def delete_candidate_records(self, session_id: str) -> bool:
        """Removes the session and the invitation (which holds the candidate's name and email). The audit log keeps
        only ids, so nothing personal is left behind."""
        with self.sessionmaker.begin() as db:
            row = db.get(SessionRow, session_id)
            if row is None:
                return False
            invitation_id = row.invitation_id
            db.delete(row)
            db.flush()
            db.execute(delete(InvitationRow).where(InvitationRow.id == invitation_id))
            return True

    def delete_invitations_without_sessions(self, older_than: float) -> int:
        """Invitations that were never used and are long past (they still hold a name and email)."""
        with self.sessionmaker.begin() as db:
            result = db.execute(delete(InvitationRow).where(InvitationRow.session_id.is_(None), InvitationRow.created_at < older_than))
            return result.rowcount or 0

    # ---- audit log -------------------------------------------------------------------------
    # ---- platform settings changed on the Admin screen ---------------------------------------
    def app_settings(self) -> Dict[str, Any]:
        with self.sessionmaker() as db:
            return {r.key: r.value for r in db.scalars(select(AppSettingRow))}

    def set_app_settings(self, values: Dict[str, Any], by: str) -> None:
        now = time.time()
        with self.sessionmaker.begin() as db:
            for key, value in values.items():
                row = db.get(AppSettingRow, key)
                if row is None:
                    db.add(AppSettingRow(key=key, value=value, updated_by=by[:200], updated_at=now))
                else:
                    row.value, row.updated_by, row.updated_at = value, by[:200], now

    def audit(self, actor: str, action: str, target: Optional[str] = None, detail: Optional[Dict[str, Any]] = None) -> None:
        with self.sessionmaker.begin() as db:
            db.add(AuditRow(ts=time.time(), actor=actor[:200], action=action[:80], target=(target or None),
                            detail=detail or {}))

    def audit_entries(self, limit: int = 200, action: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.sessionmaker() as db:
            q = select(AuditRow).order_by(AuditRow.id.desc()).limit(limit)
            if action:
                q = q.where(AuditRow.action == action)
            return [{"id": r.id, "ts": r.ts, "actor": r.actor, "action": r.action, "target": r.target, "detail": r.detail}
                    for r in db.scalars(q)]

    # ---- whole-store reset (demo sandbox only) ---------------------------------------------
    def clear_all(self) -> None:
        with self.sessionmaker.begin() as db:
            for table in (SessionRow, InvitationRow, RoleRow, AuditRow):
                db.execute(delete(table))


class SqlInviteRepo:
    """Invitations in the database. mark_used is one UPDATE with a condition, so it is atomic."""

    def __init__(self, store: Store) -> None:
        self.store = store

    @staticmethod
    def _inv(r: InvitationRow) -> Invitation:
        return Invitation(r.id, r.role_id, r.candidate_name, r.candidate_email, r.slot_start, r.expires_at,
                          r.extra_time_pct, r.used, r.session_id, r.created_at, tuple(r.skills or ()), r.reminders or 0, r.interview_mode or "bank", r.invite_sent_at, bool(r.open_link), r.candidate_id)

    def add(self, inv: Invitation, token_hash: str) -> None:
        with self.store.sessionmaker.begin() as db:
            db.add(InvitationRow(id=inv.id, role_id=inv.role_id, candidate_name=inv.candidate_name,
                                 candidate_email=inv.candidate_email, slot_start=inv.slot_start, expires_at=inv.expires_at,
                                 extra_time_pct=inv.extra_time_pct, token_hash=token_hash, used=False, session_id=None,
                                 created_at=inv.created_at, skills=list(inv.skills), interview_mode=inv.interview_mode, open_link=inv.open_link, candidate_id=inv.candidate_id))

    def by_hash(self, token_hash: str) -> Optional[Invitation]:
        with self.store.sessionmaker() as db:
            r = db.scalar(select(InvitationRow).where(InvitationRow.token_hash == token_hash))
            return self._inv(r) if r else None

    def by_id(self, invitation_id: str) -> Optional[Invitation]:
        with self.store.sessionmaker() as db:
            r = db.get(InvitationRow, invitation_id)
            return self._inv(r) if r else None

    def set_hash(self, invitation_id: str, token_hash: str) -> None:
        with self.store.sessionmaker.begin() as db:
            db.execute(update(InvitationRow).where(InvitationRow.id == invitation_id).values(token_hash=token_hash))

    def mark_used(self, invitation_id: str, session_id: str) -> bool:
        with self.store.sessionmaker.begin() as db:
            result = db.execute(update(InvitationRow)
                                .where(InvitationRow.id == invitation_id, InvitationRow.used.is_(False))
                                .values(used=True, session_id=session_id))
            return result.rowcount == 1

    def mark_unused(self, invitation_id: str) -> None:
        with self.store.sessionmaker.begin() as db:
            db.execute(update(InvitationRow).where(InvitationRow.id == invitation_id).values(used=False, session_id=None))

    def all(self) -> List[Invitation]:
        with self.store.sessionmaker() as db:
            return [self._inv(r) for r in db.scalars(select(InvitationRow).order_by(InvitationRow.created_at))]

    def upcoming(self, now: float, until: float) -> List[Invitation]:
        with self.store.sessionmaker() as db:
            rows = db.scalars(select(InvitationRow).where(InvitationRow.used.is_(False), InvitationRow.slot_start > now,
                                                          InvitationRow.slot_start <= until).order_by(InvitationRow.slot_start))
            return [self._inv(r) for r in rows]

    def claim_reminder(self, invitation_id: str, bit: int) -> bool:
        """One UPDATE with a condition: only the first caller sets the bit."""
        with self.store.sessionmaker.begin() as db:
            result = db.execute(update(InvitationRow)
                                .where(InvitationRow.id == invitation_id, InvitationRow.reminders.op("&")(bit) == 0)
                                .values(reminders=InvitationRow.reminders.op("|")(bit)))
            return result.rowcount == 1

    def mark_sent(self, invitation_id: str, when: float) -> None:
        with self.store.sessionmaker.begin() as db:
            db.execute(update(InvitationRow).where(InvitationRow.id == invitation_id).values(invite_sent_at=when))

    def reschedule(self, invitation_id: str, slot_start: float, expires_at: float, token_hash: str, now: float, open_link: bool = False) -> bool:
        """One UPDATE with a condition: a new time and link only while nobody has used the invitation."""
        with self.store.sessionmaker.begin() as db:
            result = db.execute(update(InvitationRow).where(InvitationRow.id == invitation_id, InvitationRow.used.is_(False))
                                .values(slot_start=slot_start, expires_at=expires_at, token_hash=token_hash, created_at=now,
                                        reminders=0, invite_sent_at=None, open_link=open_link))
            return result.rowcount == 1

    def link_candidate(self, invitation_id: str, candidate_id: str) -> None:
        with self.store.sessionmaker.begin() as db:
            db.execute(update(InvitationRow).where(InvitationRow.id == invitation_id).values(candidate_id=candidate_id))

    def rename_and_revoke(self, candidate_id: str, name: str, email: str, revoke: bool = True) -> int:
        """The candidate's name or email changed: every invitation of theirs carries the new details, and the links nobody has
        used yet stop working (their stored hash is replaced by a random one). Returns how many links were revoked."""
        import secrets
        revoked = 0
        with self.store.sessionmaker.begin() as db:
            for r in db.scalars(select(InvitationRow).where(InvitationRow.candidate_id == candidate_id)):
                r.candidate_name, r.candidate_email = name, email
                if revoke and not r.used:
                    r.token_hash = secrets.token_hex(32)
                    revoked += 1
        return revoked

    def clear(self) -> None:
        with self.store.sessionmaker.begin() as db:
            db.execute(delete(SessionRow))
            db.execute(delete(InvitationRow))
