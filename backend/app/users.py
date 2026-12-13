"""Staff accounts: creating users, signing in, sessions, password changes and authenticator-app codes.

Security choices, so they are easy to review:
- passwords: argon2id; no composition rules but length, a common-password list and no email or name inside
- sign-in: the same answer for a wrong password, an unknown email and a locked or disabled account
- lockout: 5 wrong passwords lock the account for 15 minutes (counted in the database, so it works across servers)
- sessions: a random token in an HttpOnly cookie; only its hash is stored; a fixed lifetime plus an idle timeout;
  changing or resetting a password signs out every other session
- authenticator codes: optional or required by MFA_POLICY; secrets are encrypted in the database; a code works once
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import List, Optional, Tuple

from sqlalchemy import delete, func, select, update

from . import auth
from .config import Config
from .emailcheck import is_valid_email
from .db import AuthSessionRow, Store, UserRow

ROLES = ("admin", "recruiter", "sme")
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 15 * 60


class AuthError(Exception):
    """code: invalid_credentials, mfa_required, bad_password, weak_password, not_found, conflict, forbidden."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class User:
    id: str
    email: str
    name: str
    role: str
    must_change_password: bool = False
    totp_enabled: bool = False
    active: bool = True
    created_at: float = 0.0
    last_login_at: Optional[float] = None

    def public(self) -> dict:
        return {"id": self.id, "email": self.email, "name": self.name, "role": self.role,
                "must_change_password": self.must_change_password, "mfa_enabled": self.totp_enabled,
                "active": self.active, "created_at": self.created_at, "last_login_at": self.last_login_at}


def _user(r: UserRow) -> User:
    return User(r.id, r.email, r.name, r.role, r.must_change_password, r.totp_enabled, r.active, r.created_at, r.last_login_at)


DEV_USER = User("dev", "dev@localhost", "Developer", "admin")
DEMO_USER = User("demo", "demo@sandbox", "Demo visitor", "admin")


class AuthService:
    def __init__(self, store: Store, config: Config, clock=time.time) -> None:
        self.store, self.config, self.clock = store, config, clock
        self.fernet = auth.make_fernet(config.secret_key)

    # ---- accounts -------------------------------------------------------------------------------
    @staticmethod
    def _clean_email(email: str) -> str:
        email = (email or "").strip().lower()
        if not is_valid_email(email):
            raise AuthError("invalid", "Enter a valid email address.")
        return email

    def count_users(self) -> int:
        with self.store.sessionmaker() as db:
            return db.scalar(select(func.count()).select_from(UserRow)) or 0

    def create_user(self, email: str, name: str, role: str, password: Optional[str] = None) -> Tuple[User, Optional[str]]:
        """Returns the user and the temporary password to hand over (None when a password was given by the caller)."""
        email = self._clean_email(email)
        if role not in ROLES:
            raise AuthError("invalid", "Role must be one of %s." % ", ".join(ROLES))
        if not name.strip():
            raise AuthError("invalid", "Enter a name.")
        temporary = None
        if password is None:
            temporary = password = auth.generate_temporary_password()
        else:
            problems = auth.password_problems(password, email, name)
            if problems:
                raise AuthError("weak_password", " ".join(problems))
        now = self.clock()
        row = UserRow(id=uuid.uuid4().hex, email=email, name=name.strip(), role=role, password_hash=auth.hash_password(password),
                      must_change_password=temporary is not None, active=True, failed_attempts=0, locked_until=0.0,
                      totp_enabled=False, totp_last_counter=-1, created_at=now, password_changed_at=now)
        with self.store.sessionmaker.begin() as db:
            if db.scalar(select(UserRow.id).where(UserRow.email == email)):
                raise AuthError("conflict", "An account with that email already exists.")
            db.add(row)
        return _user(row), temporary

    def get(self, user_id: str) -> Optional[User]:
        with self.store.sessionmaker() as db:
            r = db.get(UserRow, user_id)
            return _user(r) if r else None

    def list_users(self) -> List[User]:
        with self.store.sessionmaker() as db:
            return [_user(r) for r in db.scalars(select(UserRow).order_by(UserRow.created_at))]

    def _active_admins(self, db) -> int:
        return db.scalar(select(func.count()).select_from(UserRow).where(UserRow.role == "admin", UserRow.active.is_(True))) or 0

    def update_user(self, user_id: str, role: Optional[str] = None, active: Optional[bool] = None) -> User:
        with self.store.sessionmaker.begin() as db:
            r = db.get(UserRow, user_id)
            if r is None:
                raise AuthError("not_found")
            leaving_admin = r.role == "admin" and r.active and ((role is not None and role != "admin") or active is False)
            if leaving_admin and self._active_admins(db) <= 1:
                raise AuthError("conflict", "There must always be at least one active admin.")
            if role is not None:
                if role not in ROLES:
                    raise AuthError("invalid", "Role must be one of %s." % ", ".join(ROLES))
                r.role = role
            if active is not None:
                r.active = active
                if not active:
                    db.execute(delete(AuthSessionRow).where(AuthSessionRow.user_id == user_id))  # sign them out now
            return _user(r)

    def reset_password(self, user_id: str) -> Tuple[User, str]:
        temporary = auth.generate_temporary_password()
        with self.store.sessionmaker.begin() as db:
            r = db.get(UserRow, user_id)
            if r is None:
                raise AuthError("not_found")
            r.password_hash, r.must_change_password = auth.hash_password(temporary), True
            r.failed_attempts, r.locked_until, r.password_changed_at = 0, 0.0, self.clock()
            db.execute(delete(AuthSessionRow).where(AuthSessionRow.user_id == user_id))
            return _user(r), temporary

    def reset_mfa(self, user_id: str) -> User:
        with self.store.sessionmaker.begin() as db:
            r = db.get(UserRow, user_id)
            if r is None:
                raise AuthError("not_found")
            r.totp_secret_enc, r.totp_enabled, r.totp_last_counter = None, False, -1
            return _user(r)

    # ---- sign in and out --------------------------------------------------------------------------
    def login(self, email: str, password: str, otp: Optional[str] = None, ip: str = "", user_agent: str = "") -> Tuple[str, User]:
        """Checks the credentials. The failure counters are saved even when the sign-in fails, so the error is raised
        only after the database transaction has been committed."""
        now = self.clock()
        email = (email or "").strip().lower()
        failure: Optional[AuthError] = None
        token = ""
        user: Optional[User] = None
        with self.store.sessionmaker.begin() as db:
            r = db.scalar(select(UserRow).where(UserRow.email == email).with_for_update()) if email else None

            def count_failure(row: UserRow) -> None:
                row.failed_attempts += 1
                if row.failed_attempts >= MAX_FAILED_ATTEMPTS:
                    row.failed_attempts, row.locked_until = 0, now + LOCKOUT_SECONDS

            if r is None or not r.active or r.locked_until > now:
                auth.verify_password(auth.DUMMY_HASH, password or "")  # the same time as a real check; locking is not revealed
                failure = AuthError("invalid_credentials")
            elif not auth.verify_password(r.password_hash, password or ""):
                count_failure(r)
                failure = AuthError("invalid_credentials")
            elif r.totp_enabled and not otp:
                failure = AuthError("mfa_required")  # the password was right, so asking for the code reveals nothing new
            else:
                counter = None
                if r.totp_enabled:
                    secret = auth.decrypt(self.fernet, r.totp_secret_enc or "")
                    counter = auth.verify_totp(secret or "", otp or "", now, last_counter=r.totp_last_counter) if secret else None
                    if counter is None:
                        count_failure(r)
                        failure = AuthError("invalid_credentials")
                if failure is None:
                    if counter is not None:
                        r.totp_last_counter = counter
                    r.failed_attempts, r.last_login_at = 0, now
                    if auth.password_needs_rehash(r.password_hash):
                        r.password_hash = auth.hash_password(password)
                    token = auth.new_session_token()
                    db.add(AuthSessionRow(id=auth.session_token_hash(token), user_id=r.id, created_at=now,
                                          expires_at=now + self.config.session_hours * 3600, last_seen_at=now,
                                          ip=ip[:64] or None, user_agent=user_agent[:300] or None))
                    user = _user(r)
        if failure is not None:
            raise failure
        return token, user  # type: ignore[return-value]

    def logout(self, token: str) -> None:
        with self.store.sessionmaker.begin() as db:
            db.execute(delete(AuthSessionRow).where(AuthSessionRow.id == auth.session_token_hash(token)))

    def session_user(self, token: Optional[str]) -> Optional[User]:
        """The signed-in user for a cookie token, or None (unknown, expired, idle too long, or account disabled)."""
        if not token:
            return None
        now = self.clock()
        with self.store.sessionmaker.begin() as db:
            s = db.get(AuthSessionRow, auth.session_token_hash(token))
            if s is None:
                return None
            if s.expires_at <= now or now - s.last_seen_at > self.config.idle_minutes * 60:
                db.delete(s)
                return None
            r = db.get(UserRow, s.user_id)
            if r is None or not r.active:
                db.delete(s)
                return None
            if now - s.last_seen_at > 60:  # touching it every request would be a write per click
                s.last_seen_at = now
            return _user(r)

    def purge_expired(self) -> int:
        now = self.clock()
        with self.store.sessionmaker.begin() as db:
            result = db.execute(delete(AuthSessionRow).where(AuthSessionRow.expires_at <= now))
            return result.rowcount or 0

    # ---- password change ------------------------------------------------------------------------
    def change_password(self, user_id: str, current: str, new: str, keep_token: Optional[str] = None) -> User:
        with self.store.sessionmaker.begin() as db:
            r = db.scalar(select(UserRow).where(UserRow.id == user_id).with_for_update())
            if r is None:
                raise AuthError("not_found")
            if not auth.verify_password(r.password_hash, current or ""):
                raise AuthError("bad_password", "The current password is not correct.")
            problems = auth.password_problems(new or "", r.email, r.name)
            if problems:
                raise AuthError("weak_password", " ".join(problems))
            if auth.verify_password(r.password_hash, new):
                raise AuthError("weak_password", "Choose a password you have not used just now.")
            r.password_hash, r.must_change_password, r.password_changed_at = auth.hash_password(new), False, self.clock()
            keep = auth.session_token_hash(keep_token) if keep_token else ""
            db.execute(delete(AuthSessionRow).where(AuthSessionRow.user_id == user_id, AuthSessionRow.id != keep))
            return _user(r)

    # ---- authenticator app -------------------------------------------------------------------------
    def mfa_begin(self, user_id: str) -> Tuple[str, str]:
        """Starts set-up: stores a new secret (not active yet) and returns it with the authenticator link."""
        secret = auth.new_totp_secret()
        with self.store.sessionmaker.begin() as db:
            r = db.get(UserRow, user_id)
            if r is None:
                raise AuthError("not_found")
            if r.totp_enabled:
                raise AuthError("conflict", "Two-step sign-in is already on.")
            r.totp_secret_enc = auth.encrypt(self.fernet, secret)
            return secret, auth.otpauth_uri(secret, r.email)

    def mfa_confirm(self, user_id: str, code: str) -> User:
        with self.store.sessionmaker.begin() as db:
            r = db.scalar(select(UserRow).where(UserRow.id == user_id).with_for_update())
            if r is None or not r.totp_secret_enc:
                raise AuthError("not_found")
            secret = auth.decrypt(self.fernet, r.totp_secret_enc)
            counter = auth.verify_totp(secret or "", code, self.clock(), last_counter=r.totp_last_counter) if secret else None
            if counter is None:
                raise AuthError("bad_code", "That code is not right. Check the time on your phone and try again.")
            r.totp_enabled, r.totp_last_counter = True, counter
            return _user(r)

    def mfa_disable(self, user_id: str, password: str) -> User:
        with self.store.sessionmaker.begin() as db:
            r = db.get(UserRow, user_id)
            if r is None:
                raise AuthError("not_found")
            if not auth.verify_password(r.password_hash, password or ""):
                raise AuthError("bad_password", "The password is not correct.")
            r.totp_secret_enc, r.totp_enabled, r.totp_last_counter = None, False, -1
            return _user(r)

    def mfa_required_for(self, user: User) -> bool:
        policy = self.config.mfa_policy
        return policy == "all" or (policy == "admins" and user.role == "admin")
