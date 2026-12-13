"""Single-use, expiring candidate links with no account (features F02, F04, F05).

Only a SHA-256 hash of each token is stored. A link works once, only inside the join window around the scheduled
slot, and a re-send invalidates the old link. Resuming after a connection drop is handled by the session, not by
reusing the link.

Storage is behind InviteRepo: an in-memory version for unit tests and a database version (app/db.py). Marking a
link as used is atomic in the repo, so two simultaneous requests with the same link cannot both succeed.
"""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass
from ..emailcheck import is_valid_email
from typing import Callable, Dict, List, Optional, Protocol, Tuple

from .settings import Settings


class InviteError(Exception):
    def __init__(self, reason: str, detail: str = "", **extra: float) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail
        self.extra = extra  # times (epoch seconds) the candidate's page shows: slot_start, opens_at, closes_at


@dataclass
class Invitation:
    id: str
    role_id: str
    candidate_name: str
    candidate_email: str
    slot_start: float  # epoch seconds
    expires_at: float  # epoch seconds
    extra_time_pct: int = 0  # per-candidate accommodation
    used: bool = False
    session_id: Optional[str] = None
    created_at: float = 0.0
    skills: Tuple[str, ...] = ()  # the candidate's own skills (from their resume). Empty means use the role's skills.
    reminders: int = 0  # which reminder emails went out: bit 2 is the one an hour before (bit 1 was a 24 hour reminder that is no longer sent)
    interview_mode: str = "bank"  # "bank": fixed questions. "adaptive": questions written by the AI and adapted to the answers. Chosen when inviting.
    invite_sent_at: Optional[float] = None  # when the invitation email was sent (None: not emailed, the recruiter shares the link by hand)
    open_link: bool = False  # a 24-hour test link: works at once and until it expires, with no slot (slot_start is when it was made)
    candidate_id: Optional[str] = None  # the candidate record (one per email) this invitation is for
    resumed: bool = False  # not stored: set when a link that was opened but not started is opened again and carries on with its session


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class InviteRepo(Protocol):
    def add(self, inv: Invitation, token_hash: str) -> None: ...
    def by_hash(self, token_hash: str) -> Optional[Invitation]: ...
    def by_id(self, invitation_id: str) -> Optional[Invitation]: ...
    def set_hash(self, invitation_id: str, token_hash: str) -> None: ...
    def mark_used(self, invitation_id: str, session_id: str) -> bool: ...
    def mark_unused(self, invitation_id: str) -> None: ...
    def all(self) -> List[Invitation]: ...
    def upcoming(self, now: float, until: float) -> List[Invitation]: ...
    def claim_reminder(self, invitation_id: str, bit: int) -> bool: ...
    def mark_sent(self, invitation_id: str, when: float) -> None: ...
    def reschedule(self, invitation_id: str, slot_start: float, expires_at: float, token_hash: str, now: float, open_link: bool = False) -> bool: ...
    def link_candidate(self, invitation_id: str, candidate_id: str) -> None: ...
    def rename_and_revoke(self, candidate_id: str, name: str, email: str, revoke: bool = True) -> int: ...
    def clear(self) -> None: ...


class MemoryInviteRepo:
    def __init__(self) -> None:
        self._by_hash: Dict[str, Invitation] = {}
        self._by_id: Dict[str, Invitation] = {}
        self._hash_of_id: Dict[str, str] = {}

    def add(self, inv: Invitation, token_hash: str) -> None:
        self._by_hash[token_hash] = inv
        self._by_id[inv.id] = inv
        self._hash_of_id[inv.id] = token_hash

    def by_hash(self, token_hash: str) -> Optional[Invitation]:
        return self._by_hash.get(token_hash)

    def by_id(self, invitation_id: str) -> Optional[Invitation]:
        return self._by_id.get(invitation_id)

    def set_hash(self, invitation_id: str, token_hash: str) -> None:
        self._by_hash.pop(self._hash_of_id[invitation_id], None)
        self._by_hash[token_hash] = self._by_id[invitation_id]
        self._hash_of_id[invitation_id] = token_hash

    def mark_used(self, invitation_id: str, session_id: str) -> bool:
        inv = self._by_id[invitation_id]
        if inv.used:
            return False
        inv.used, inv.session_id = True, session_id
        return True

    def mark_unused(self, invitation_id: str) -> None:
        inv = self._by_id[invitation_id]
        inv.used, inv.session_id = False, None

    def all(self) -> List[Invitation]:
        return list(self._by_id.values())

    def upcoming(self, now: float, until: float) -> List[Invitation]:
        return [i for i in self._by_id.values() if not i.used and now < i.slot_start <= until]

    def claim_reminder(self, invitation_id: str, bit: int) -> bool:
        inv = self._by_id[invitation_id]
        if inv.reminders & bit:
            return False
        inv.reminders |= bit
        return True

    def mark_sent(self, invitation_id: str, when: float) -> None:
        self._by_id[invitation_id].invite_sent_at = when

    def reschedule(self, invitation_id: str, slot_start: float, expires_at: float, token_hash: str, now: float, open_link: bool = False) -> bool:
        """A new time and a new link for an invitation nobody has used. The invitation counts as new: no reminder sent, not emailed yet."""
        inv = self._by_id[invitation_id]
        if inv.used:
            return False
        self.set_hash(invitation_id, token_hash)
        inv.slot_start, inv.expires_at, inv.created_at, inv.reminders, inv.invite_sent_at = slot_start, expires_at, now, 0, None
        inv.open_link = open_link
        return True

    def link_candidate(self, invitation_id: str, candidate_id: str) -> None:
        self._by_id[invitation_id].candidate_id = candidate_id

    def rename_and_revoke(self, candidate_id: str, name: str, email: str, revoke: bool = True) -> int:
        import secrets
        revoked = 0
        for inv in self._by_id.values():
            if inv.candidate_id == candidate_id:
                inv.candidate_name, inv.candidate_email = name, email
                if revoke and not inv.used:
                    self.set_hash(inv.id, secrets.token_hex(32))
                    revoked += 1
        return revoked

    def clear(self) -> None:
        self._by_hash.clear()
        self._by_id.clear()
        self._hash_of_id.clear()


class InviteService:
    def __init__(self, settings: Settings, clock: Callable[[], float] = time.time, repo: Optional[InviteRepo] = None) -> None:
        self.settings = settings
        self.clock = clock
        self.repo: InviteRepo = repo if repo is not None else MemoryInviteRepo()

    def create(self, role_id: str, candidate_name: str, candidate_email: str, slot_start: float,
               expires_at: Optional[float] = None, extra_time_pct: int = 0,
               skills: Optional[List[str]] = None, interview_mode: str = "bank", open_link: bool = False,
               candidate_id: Optional[str] = None) -> Tuple[Invitation, str]:
        if interview_mode not in ("adaptive", "bank"):
            raise ValueError("interview_mode must be adaptive or bank")
        if not is_valid_email(candidate_email):
            raise ValueError("candidate_email looks invalid")
        if extra_time_pct < 0:
            raise ValueError("extra_time_pct cannot be negative")
        if open_link:
            slot_start = self.clock()
            expires_at = slot_start + self.settings.open_link_seconds
        if expires_at is None:
            expires_at = slot_start + self.settings.join_late_seconds
        if expires_at <= slot_start:
            raise ValueError("expires_at must be after slot_start")
        tags = []
        for raw in skills or []:
            t = str(raw).strip().lower()
            if not t or len(t) > 40:
                raise ValueError("each skill must be 1 to 40 characters")
            if t not in tags:
                tags.append(t)
        if len(tags) > 30:
            raise ValueError("at most 30 skills per candidate")
        inv = Invitation(uuid.uuid4().hex, role_id, candidate_name.strip(), candidate_email.strip().lower(),
                         slot_start, expires_at, extra_time_pct, created_at=self.clock(), skills=tuple(tags),
                         interview_mode=interview_mode, open_link=open_link, candidate_id=candidate_id)
        token = secrets.token_urlsafe(32)
        self.repo.add(inv, _hash(token))
        return inv, token

    def resend(self, invitation_id: str) -> str:
        """Issue a fresh link and invalidate the old one (F05)."""
        inv = self.repo.by_id(invitation_id)
        if inv is None:
            raise InviteError("invalid")
        if inv.used:
            raise InviteError("already_used")
        token = secrets.token_urlsafe(32)
        self.repo.set_hash(inv.id, _hash(token))
        return token

    def window(self, inv: Invitation) -> Tuple[float, float]:
        """When the link works: from a few minutes before the slot (5) until a few minutes after it starts (15), or the invitation's
        own end time if that is earlier. Someone who joins in time keeps going after the window closes; only starting is limited."""
        if inv.open_link:  # a 24-hour link works from when it was made until it expires
            return (inv.slot_start, inv.expires_at)
        return (inv.slot_start - self.settings.join_early_seconds,
                min(inv.expires_at, inv.slot_start + self.settings.join_late_seconds))

    def reschedule(self, invitation_id: str, slot_start: Optional[float], now: Optional[float] = None, open_link: bool = False) -> str:
        """A new time (or, with `open_link`, a 24-hour link starting now) and a fresh link for a candidate who has not joined
        (the old link stops working). Returns the new token."""
        now = self.clock() if now is None else now
        inv = self.repo.by_id(invitation_id)
        if inv is None:
            raise InviteError("invalid")
        if inv.used:
            raise InviteError("already_used")
        if open_link:
            slot_start, expires_at = now, now + self.settings.open_link_seconds
        else:
            if slot_start is None:
                raise ValueError("choose a date and time")
            expires_at = slot_start + self.settings.join_late_seconds
        if expires_at <= now:
            raise ValueError("the new time must be in the future")
        token = secrets.token_urlsafe(32)
        if not self.repo.reschedule(inv.id, slot_start, expires_at, _hash(token), now, open_link):
            raise InviteError("already_used")
        return token

    def mark_sent(self, invitation_id: str, when: Optional[float] = None) -> None:
        self.repo.mark_sent(invitation_id, self.clock() if when is None else when)

    def redeem(self, token: str, now: Optional[float] = None, resume_if: Optional[Callable[[str], bool]] = None) -> Invitation:
        """Open a link. The first time it creates the session. Opened again before the test has started (`resume_if(session_id)` says
        so), it carries on with the same session instead of failing: a candidate who left the welcome page can come back. Once the test
        has started the link is closed. The time window applies every time."""
        now = self.clock() if now is None else now
        inv = self.repo.by_hash(_hash(token))
        if inv is None:
            raise InviteError("invalid")
        if inv.used:
            if resume_if is None or not inv.session_id or not resume_if(inv.session_id):
                raise InviteError("already_used")
            opens_at, closes_at = self.window(inv)
            if now > closes_at:
                raise InviteError("expired", slot_start=inv.slot_start, opens_at=opens_at, closes_at=closes_at)
            inv.resumed = True
            return inv
        opens_at, closes_at = self.window(inv)
        if now < opens_at:
            raise InviteError("too_early", "opens_at=%d" % opens_at, slot_start=inv.slot_start, opens_at=opens_at, closes_at=closes_at)
        if now > closes_at:
            raise InviteError("expired", slot_start=inv.slot_start, opens_at=opens_at, closes_at=closes_at)
        session_id = uuid.uuid4().hex
        if not self.repo.mark_used(inv.id, session_id):  # atomic: a simultaneous second request loses here
            raise InviteError("already_used")
        inv.used, inv.session_id, inv.resumed = True, session_id, False
        return inv

    def release(self, invitation_id: str) -> None:
        """Give a link back when the session could not be created after it was redeemed."""
        self.repo.mark_unused(invitation_id)

    def upcoming(self, now: float, until: float) -> List[Invitation]:
        """Links not used yet whose slot starts between now and `until` (for reminder emails)."""
        return self.repo.upcoming(now, until)

    def claim_reminder(self, invitation_id: str, bit: int) -> bool:
        """True for exactly one caller per reminder, so a reminder is never sent twice."""
        return self.repo.claim_reminder(invitation_id, bit)

    # convenience used by the API and tests
    def all(self) -> List[Invitation]:
        return self.repo.all()

    def reset(self) -> None:
        self.repo.clear()
