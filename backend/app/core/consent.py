"""The consent a candidate accepts on the welcome page, kept on the server.

The text is a single piece of code, so what the candidate reads and what is recorded are the same words. When the candidate agrees, the
server saves which text (its version and the words themselves), when, and a fingerprint of the words. The record is part of the candidate's
session, so it is kept for as long as the candidate's record (RECORD_RETENTION_DAYS, 365 days by default) and removed with it when the
candidate asks for deletion. An entry with only the session id, the version and the time also goes in the audit log.

The wording was confirmed by Legal (consent-v2). When it changes, change CONSENT_VERSION too: a record always says which text it was.
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict

CONSENT_VERSION = "consent-v2"
CONSENT_FINAL = True  # Legal approved this wording
# The wording Legal confirmed. The three numbers are the platform's own settings, so the text always says what really happens: with the
# defaults (10 seconds, 60 days, 365 days) it is word for word the confirmed text. A different number is a change to review with Legal.
CONSENT_TEMPLATE = ("I understand that I am speaking with an AI interviewer. This session is recorded on video with sound, and my answers are "
                    "transcribed and rated by AI. It is monitored: leaving this window, pasting, typing patterns, and, through my camera, whether "
                    "my face is in view, where I look and whether a phone, book or second screen appears. If I leave this window for {away} seconds, "
                    "the test ends. Recordings are kept for {media} days and my other records for {record} days. A person reviews the recording and "
                    "scorecard, and a person always reviews any concern before a hiring decision.")


def consent_text(away_seconds: int = 10, media_days: int = 60, record_days: int = 365) -> str:
    return CONSENT_TEMPLATE.format(away=away_seconds, media=media_days or 60, record=record_days or 365)


CONSENT_TEXT = consent_text()  # with the default numbers


def text_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_record(accepted_at: float, text: str = CONSENT_TEXT) -> Dict[str, Any]:
    """What is saved when the candidate agrees to the text they were shown (the exact words)."""
    return {"version": CONSENT_VERSION, "final": CONSENT_FINAL, "text": text,
            "text_sha256": text_fingerprint(text), "accepted_at": accepted_at}
