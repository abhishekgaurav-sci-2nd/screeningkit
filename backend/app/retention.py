"""Retention and deletion of candidate data.

Recordings are the heaviest and most sensitive part, so they have their own, shorter period. The periods come from
configuration (MEDIA_RETENTION_DAYS, RECORD_RETENTION_DAYS). Recordings: 60 days (decided). Candidate records: 365 days (not yet confirmed).
Everything here can run as a dry run first. Nothing is removed unless the caller asks for it.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from .context import AppContext


def purge_media(ctx: AppContext, days: Optional[int] = None, dry_run: bool = False, now: Optional[float] = None) -> Dict[str, Any]:
    """Remove the recordings and audio of sessions older than `days`. The scores and decisions stay."""
    days = ctx.config.media_retention_days if days is None else days
    if days <= 0:
        return {"sessions": 0, "files": 0, "dry_run": dry_run, "note": "retention is switched off (0 days)"}
    cutoff = (now or time.time()) - days * 86400
    sessions = [s for s in ctx.store.session_ages() if s["created_at"] < cutoff]
    files = 0
    for s in sessions:
        count = ctx.media.count_session(s["session_id"])
        files += count
        if not dry_run and count:
            ctx.media.delete_session(s["session_id"])
    if not dry_run and sessions:
        ctx.store.audit("system", "retention.purge_media", None, {"days": days, "sessions": len(sessions), "files": files})
    return {"sessions": len(sessions), "files": files, "dry_run": dry_run}


def purge_records(ctx: AppContext, days: Optional[int] = None, dry_run: bool = False, now: Optional[float] = None) -> Dict[str, Any]:
    """Remove whole candidate records (session, recordings, invitation with name and email) older than `days`."""
    days = ctx.config.record_retention_days if days is None else days
    if days <= 0:
        return {"sessions": 0, "invitations": 0, "dry_run": dry_run, "note": "retention is switched off (0 days)"}
    cutoff = (now or time.time()) - days * 86400
    old = [s for s in ctx.store.session_ages() if s["created_at"] < cutoff]
    unused = 0
    if not dry_run:
        for s in old:
            ctx.media.delete_session(s["session_id"])
            ctx.store.delete_candidate_records(s["session_id"])
        unused = ctx.store.delete_invitations_without_sessions(cutoff)
        for key in ctx.store.delete_stale_candidates(cutoff):  # people nobody has invited for the whole period, with their resumes
            ctx.media.delete(key)
        ctx.store.audit("system", "retention.purge_records", None, {"days": days, "sessions": len(old), "unused_invitations": unused})
    return {"sessions": len(old), "invitations": len(old) + unused, "dry_run": dry_run}


def delete_candidate(ctx: AppContext, session_id: str, actor: str = "system") -> bool:
    """A deletion request: everything held about one candidate goes. Returns False if there was nothing to delete."""
    candidate_id = ctx.store.candidate_of_session(session_id)
    ctx.media.delete_session(session_id)
    for refs in (getattr(ctx, "face_refs", None),):  # pictures held in memory
        if refs is not None:
            refs.drop(session_id)
    removed = ctx.store.delete_candidate_records(session_id)
    if removed and candidate_id:  # the candidate record and the resume go too, unless the person is on another requirement
        resume = ctx.store.delete_candidate_if_unreferenced(candidate_id)
        if resume:
            ctx.media.delete(resume)
    if removed:
        ctx.store.audit(actor, "candidate.delete", session_id, {})  # the id only
    return removed


def sessions_for_email(ctx: AppContext, email: str) -> List[str]:
    email = email.strip().lower()
    return [s["session_id"] for s in ctx.store.session_ages() if s["email"] == email]
