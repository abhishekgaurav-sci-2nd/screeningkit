"""Email for candidates: the invitation (with the calendar file) and two reminders, sent through Amazon SES.

Off by default (EMAIL_BACKEND=none): the recruiter shares the link by hand, as before. The demo sandbox never sends email.
Credentials come from boto3's normal chain (AWS_PROFILE on a laptop, the instance role on EC2). The sender address must be
verified in SES, and while the account is in the SES sandbox every recipient must be verified too.

A failed email never blocks an invitation: the caller gets the error text and tells the recruiter to share the link by hand.
The reminders cannot carry the link, because only a hash of it is stored; they point back to the invitation email.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from html import escape
from typing import Any, Callable, List, Optional, Tuple

log = logging.getLogger("screenkit")

REMINDER_1H = 2  # the bit kept on the invitation (bit 1 was a 24 hour reminder that is no longer sent; the number stays so old rows read the same)
_SLACK = 300  # no reminder for an invitation made within 5 minutes of the reminder time: the invitation email just went out


IST = timezone(timedelta(hours=5, minutes=30), "IST")  # India has no daylight saving, so a fixed offset is exact


def _clock(d: datetime) -> str:
    return "%d:%02d %s" % (d.hour % 12 or 12, d.minute, "AM" if d.hour < 12 else "PM")


def slot_text(slot_start: float) -> str:
    """The slot in Indian Standard Time, the one time zone the product uses everywhere (for example "Thursday 3 December 2026, 5:00 PM IST")."""
    d = datetime.fromtimestamp(slot_start, tz=IST)
    return "%s %d %s %d, %s IST" % (d.strftime("%A"), d.day, d.strftime("%B"), d.year, _clock(d))


def _paragraphs(parts: List[str]) -> Tuple[str, str]:
    """The same paragraphs as plain text and as simple HTML (a line starting with 'LINK ' becomes a link)."""
    text, html = [], []
    for p in parts:
        if p.startswith("LINK "):
            url = p[5:]
            text.append(url)
            html.append('<p><a href="%s">%s</a></p>' % (escape(url, quote=True), escape(url)))
        else:
            text.append(p)
            html.append("<p>%s</p>" % escape(p))
    return "\n\n".join(text), "<html><body style=\"font-family:Arial,sans-serif;line-height:1.5\">%s</body></html>" % "".join(html)


def window_text(slot_start: float, early_minutes: int = 5, late_minutes: int = 15) -> str:
    """When the link works, in IST: from a few minutes before the slot until a few minutes after it starts (for example "4:55 PM to 5:15 PM IST")."""
    opens = datetime.fromtimestamp(slot_start - early_minutes * 60, tz=IST)
    closes = datetime.fromtimestamp(slot_start + late_minutes * 60, tz=IST)
    return "%s to %s IST" % (_clock(opens), _clock(closes))


def _link_rules(slot_start: float, early_minutes: int, late_minutes: int) -> str:
    return ("The link opens %d minutes before your slot and stops working %d minutes after it starts (%s), so open it on time. "
            "It works once." % (early_minutes, late_minutes, window_text(slot_start, early_minutes, late_minutes)))


def invitation_message(name: str, role_title: str, slot_start: float, link: str, join_early_minutes: int = 5,
                       join_late_minutes: int = 15, rescheduled: bool = False, open_until: Optional[float] = None) -> Tuple[str, str, str]:
    """`open_until`: a 24-hour test link. There is no slot: the candidate can start any time until then."""
    if open_until is not None:
        text, html = _paragraphs([
            "Hello %s," % name,
            "You are invited to a technical screening for the %s role. It takes about 60 minutes and is led by an AI interviewer. "
            "A person reviews every result before any decision." % role_title,
            "Your test link is valid until %s. You can start at any time before then, but start only when you have about an hour "
            "free. The link works once." % slot_text(open_until),
            "LINK " + link,
            "Before you start: use a laptop or desktop with Chrome or Edge, a working camera and microphone, a quiet room and a stable "
            "internet connection. The session is recorded on video with sound.",
        ])
        if rescheduled:
            text = text.replace("You are invited to a technical screening", "Here is a new link for your technical screening", 1)
        return ("New link for your technical screening: %s" if rescheduled else "Your technical screening: %s") % role_title, text, html
    if rescheduled:
        subject = "New time for your technical screening: %s" % role_title
        intro = ("Your technical screening for the %s role has a new time. Your earlier time and link no longer work, so please use "
                 "the new link below." % role_title)
    else:
        subject = "Your technical screening: %s" % role_title
        intro = ("You are invited to a technical screening for the %s role. It takes about 60 minutes and is led by an AI interviewer. "
                 "A person reviews every result before any decision." % role_title)
    text, html = _paragraphs([
        "Hello %s," % name,
        intro,
        "Your slot: %s." % slot_text(slot_start),
        _link_rules(slot_start, join_early_minutes, join_late_minutes),
        "LINK " + link,
        "Before you start: use a laptop or desktop with Chrome or Edge, a working camera and microphone, a quiet room and a stable "
        "internet connection. The session is recorded on video with sound.",
        "A calendar invitation is attached. If you cannot make the slot, reply to this email.",
    ])
    return subject, text, html


def reminder_message(name: str, role_title: str, slot_start: float, join_early_minutes: int = 5,
                     join_late_minutes: int = 15) -> Tuple[str, str, str]:
    """The reminder an hour before the slot. It cannot carry the link (only a hash of it is stored), so it points to the invitation email."""
    subject = "Reminder: your technical screening starts in about an hour"
    text, html = _paragraphs([
        "Hello %s," % name,
        "This is a reminder that your technical screening for the %s role starts in about an hour: %s." % (role_title, slot_text(slot_start)),
        "Use the personal link from your invitation email. " + _link_rules(slot_start, join_early_minutes, join_late_minutes) +
        " If you cannot find the email, reply to this one and we will send a new link.",
        "Please use Chrome or Edge on a laptop or desktop, with your camera and microphone allowed, in a quiet room.",
    ])
    return subject, text, html


def build_raw(sender: str, to: str, subject: str, text: str, html: str, reply_to: str = "",
              ics: Optional[str] = None) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to  # the address only: a display name in a header would invite injection
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    if ics:
        msg.add_attachment(ics.encode("utf-8"), maintype="text", subtype="calendar", filename="candidate-screening.ics",
                           params={"method": "REQUEST"})
    return bytes(msg)


class NullMailer:
    enabled = False

    def send(self, to: str, subject: str, text: str, html: str, ics: Optional[str] = None) -> None:  # pragma: no cover - never called
        raise RuntimeError("email is not set up")


class SesMailer:
    enabled = True

    def __init__(self, sender: str, reply_to: str = "", region: str = "", client: Any = None) -> None:
        self.sender = sender
        self.reply_to = reply_to
        self._region = region
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:  # imported late so the app runs without boto3 when email is not used
            import boto3
            session = boto3.Session(profile_name=os.environ.get("AWS_PROFILE") or None)
            self._client = session.client("sesv2", region_name=self._region or session.region_name or None)
        return self._client

    def send(self, to: str, subject: str, text: str, html: str, ics: Optional[str] = None) -> None:
        if any(c in to for c in "\r\n,;<>") or "@" not in to:
            raise ValueError("the recipient address looks invalid")
        raw = build_raw(self.sender, to, subject, text, html, self.reply_to, ics)
        self.client.send_email(FromEmailAddress=self.sender, Destination={"ToAddresses": [to]}, Content={"Raw": {"Data": raw}})

    def check(self) -> str:  # pragma: no cover - needs a real account
        """Ask SES whether the sender is verified and whether the account can email anyone. Used by `app.cli email-check`."""
        try:
            account = self.client.get_account()
            ident = self.client.get_email_identity(EmailIdentity=self.sender)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code in ("NotFoundException",):
                return "SES does not know the sender %s in this region. Verify it in the SES console (Identities), then try again." % self.sender
            return "SES call failed (%s): %s" % (type(exc).__name__, str(exc)[:300])
        verified = ident.get("VerifiedForSendingStatus")
        sandbox = not account.get("ProductionAccessEnabled", False)
        lines = ["Sender %s: %s." % (self.sender, "verified" if verified else "NOT verified yet")]
        if sandbox:
            lines.append("The account is in the SES sandbox: it can email only verified addresses. Ask the AWS owner to request production access.")
        else:
            lines.append("The account has production access: it can email any address.")
        return ("SES works. " if verified else "SES needs attention. ") + " ".join(lines)


def build_mailer(cfg: Any, demo: bool = False) -> Any:
    """The mailer for the live system, or a switched-off one (email off, or the demo sandbox, which never sends anything)."""
    if demo or getattr(cfg, "email_backend", "none") != "ses":
        return NullMailer()
    return SesMailer(cfg.email_from, cfg.email_reply_to, cfg.ses_region)


class ReminderWorker:
    """Sends the reminder an hour before the slot. It is claimed in the database first, so it goes out at most once."""

    def __init__(self, invites: Any, mailer: Any, role_title: Callable[[str], str], clock: Callable[[], float] = time.time) -> None:
        self.invites = invites
        self.mailer = mailer
        self.role_title = role_title
        self.clock = clock
        self._thread: Optional[threading.Thread] = None

    def run_once(self) -> int:
        now = self.clock()
        sent = 0
        settings = getattr(self.invites, "settings", None)
        early = int(getattr(settings, "join_early_seconds", 300) // 60)
        late = int(getattr(settings, "join_late_seconds", 900) // 60)
        for inv in self.invites.upcoming(now, now + 3600):  # slots starting within the hour that nobody has joined yet
            if inv.reminders & REMINDER_1H or inv.created_at > inv.slot_start - 3600 - _SLACK:
                continue  # already sent, or the invitation was made too late for an hour's notice
            if not self.invites.claim_reminder(inv.id, REMINDER_1H):
                continue
            try:
                subject, text, html = reminder_message(inv.candidate_name, self.role_title(inv.role_id), inv.slot_start, early, late)
                self.mailer.send(inv.candidate_email, subject, text, html)
                sent += 1
            except Exception as exc:  # the invitation id only: the log must not hold candidate details
                log.warning("reminder for invitation %s failed (%s)", inv.id, type(exc).__name__)
        return sent

    def start(self, every_seconds: int = 60) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            while True:
                time.sleep(every_seconds)
                try:
                    self.run_once()
                except Exception:  # keep the thread alive whatever happens
                    log.exception("reminder check failed")

        self._thread = threading.Thread(target=loop, name="reminders", daemon=True)
        self._thread.start()
