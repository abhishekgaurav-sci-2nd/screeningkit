"""Minimal iCalendar (.ics) builder for the scheduled-slot invite (meeting notes, F04)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional


def _escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line: str) -> List[str]:
    """Fold lines longer than 75 octets as RFC 5545 requires."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return [line]
    parts: List[str] = []
    cur = ""
    limit = 75
    for ch in line:
        if len((cur + ch).encode("utf-8")) > limit:
            parts.append(cur)
            cur = ch
            limit = 74  # continuation lines start with a space
        else:
            cur += ch
    parts.append(cur)
    return [parts[0]] + [" " + p for p in parts[1:]]


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_ics(uid: str, summary: str, description: str, start: datetime, duration_minutes: int = 60,
              organizer_email: Optional[str] = None, now: Optional[datetime] = None) -> str:
    if start.tzinfo is None:
        raise ValueError("start must be timezone-aware")
    now = now or datetime.now(timezone.utc)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Candidate screening//EN",
        "METHOD:REQUEST",
        "BEGIN:VEVENT",
        "UID:%s" % uid,
        "DTSTAMP:%s" % _fmt(now),
        "DTSTART:%s" % _fmt(start),
        "DTEND:%s" % _fmt(start + timedelta(minutes=duration_minutes)),
        "SUMMARY:%s" % _escape(summary),
        "DESCRIPTION:%s" % _escape(description),
    ]
    if organizer_email:
        lines.append("ORGANIZER:mailto:%s" % organizer_email)
    lines += ["STATUS:CONFIRMED", "END:VEVENT", "END:VCALENDAR"]
    folded: List[str] = []
    for line in lines:
        folded.extend(_fold(line))
    return "\r\n".join(folded) + "\r\n"
