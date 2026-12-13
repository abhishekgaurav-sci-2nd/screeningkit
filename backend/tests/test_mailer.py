"""Invitation and reminder emails (Amazon SES), tested with fakes: no network, no AWS account."""
import email
import unittest
from datetime import datetime, timedelta, timezone
from email import policy

from app.core.invites import InviteService
from app.mailer import (REMINDER_1H, NullMailer, ReminderWorker, SesMailer, build_mailer, build_raw,
                        invitation_message, reminder_message, slot_text, window_text)
from helpers import HAVE_API, cleanup, make_client, JD

SLOT = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc).timestamp()


class FakeSes:
    def __init__(self):
        self.sent = []

    def send_email(self, **kw):
        self.sent.append(kw)


class FakeMailer:
    enabled = True

    def __init__(self, fail=False):
        self.fail, self.sent = fail, []

    def send(self, to, subject, text, html, ics=None):
        if self.fail:
            raise RuntimeError("MessageRejected: address is not verified")
        self.sent.append((to, subject, text, ics))


class MessageTests(unittest.TestCase):
    def test_the_invitation_carries_the_link_the_slot_and_the_calendar_file(self):
        subject, text, html = invitation_message("Rahul", "Backend engineer", SLOT, "https://screen.example.com/candidate/abc")
        self.assertIn("Backend engineer", subject)
        self.assertIn("https://screen.example.com/candidate/abc", text)
        self.assertIn('href="https://screen.example.com/candidate/abc"', html)
        self.assertIn("Thursday 3 December 2026, 3:30 PM IST", text)
        raw = build_raw("hr@example.com", "rahul@example.com", subject, text, html, "reply@example.com", "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
        msg = email.message_from_bytes(raw, policy=policy.default)
        self.assertEqual((msg["From"], msg["To"], msg["Reply-To"]), ("hr@example.com", "rahul@example.com", "reply@example.com"))
        self.assertEqual([p.get_content_type() for p in msg.iter_attachments()], ["text/calendar"])

    def test_html_in_a_name_or_role_cannot_inject_markup(self):
        _, _, html = invitation_message("<script>x</script>", "A & B", SLOT, "https://x.example/c/1")
        self.assertNotIn("<script>", html)
        self.assertIn("A &amp; B", html)

    def test_a_reminder_points_back_to_the_invitation_instead_of_carrying_a_link(self):
        subject, text, _ = reminder_message("Rahul", "Backend engineer", SLOT)
        self.assertIn("about an hour", subject)
        self.assertNotIn("http", text)
        self.assertIn("3:25 PM to 3:45 PM IST", text)  # a 10:00 UTC slot is 3:30 PM IST: the link works from 3:25 until 3:45
        self.assertEqual(slot_text(SLOT), "Thursday 3 December 2026, 3:30 PM IST")  # 10:00 UTC
        self.assertEqual(window_text(SLOT), "3:25 PM to 3:45 PM IST")
        self.assertEqual(slot_text(datetime(2026, 12, 3, 11, 30, tzinfo=timezone.utc).timestamp()), "Thursday 3 December 2026, 5:00 PM IST")
        self.assertEqual(window_text(datetime(2026, 12, 3, 11, 30, tzinfo=timezone.utc).timestamp()), "4:55 PM to 5:15 PM IST")  # a 5 pm slot
        self.assertEqual(slot_text(datetime(2026, 12, 3, 18, 30, tzinfo=timezone.utc).timestamp()), "Friday 4 December 2026, 12:00 AM IST")  # the date moves with the time zone


class SesTests(unittest.TestCase):
    def test_send_hands_one_raw_message_to_ses(self):
        ses = FakeSes()
        SesMailer("hr@example.com", client=ses).send("rahul@example.com", "Hi", "text", "<p>html</p>")
        call = ses.sent[0]
        self.assertEqual(call["FromEmailAddress"], "hr@example.com")
        self.assertEqual(call["Destination"], {"ToAddresses": ["rahul@example.com"]})
        self.assertIn(b"Subject: Hi", call["Content"]["Raw"]["Data"])

    def test_an_address_that_could_inject_headers_is_refused(self):
        for bad in ("a@b.com\nBcc: x@y.com", "a@b.com, c@d.com", "no-at-sign"):
            with self.assertRaises(ValueError):
                SesMailer("hr@example.com", client=FakeSes()).send(bad, "Hi", "t", "h")

    def test_build_mailer_is_off_unless_ses_is_chosen_and_never_on_for_the_demo(self):
        from app.config import Config
        off = Config.from_env({"APP_ENV": "test"})
        self.assertIsInstance(build_mailer(off), NullMailer)
        on = Config.from_env({"APP_ENV": "test", "EMAIL_BACKEND": "ses", "EMAIL_FROM": "hr@example.com", "AWS_REGION": "ap-south-1"})
        self.assertIsInstance(build_mailer(on), SesMailer)
        self.assertEqual(on.ses_region, "ap-south-1")
        self.assertIsInstance(build_mailer(on, demo=True), NullMailer)
        with self.assertRaises(ValueError):
            Config.from_env({"APP_ENV": "test", "EMAIL_BACKEND": "ses"})  # no sender


class ReminderTests(unittest.TestCase):
    def make(self, created_before_slot):
        clock = {"now": SLOT - created_before_slot}
        invites = InviteService(__import__("app.core.settings", fromlist=["Settings"]).Settings(), clock=lambda: clock["now"])
        inv, _ = invites.create("role-1", "Rahul", "rahul@example.com", SLOT)
        mailer = FakeMailer()
        worker = ReminderWorker(invites, mailer, lambda rid: "Backend engineer", clock=lambda: clock["now"])
        return clock, inv, mailer, worker

    def test_the_one_reminder_goes_out_an_hour_before_and_only_once(self):
        clock, inv, mailer, worker = self.make(created_before_slot=3 * 86400)
        clock["now"] = SLOT - 23 * 3600
        self.assertEqual(worker.run_once(), 0)  # no 24 hour reminder any more
        clock["now"] = SLOT - 3601
        self.assertEqual(worker.run_once(), 0)  # not an hour before yet
        clock["now"] = SLOT - 3590
        self.assertEqual(worker.run_once(), 1)
        self.assertEqual(worker.run_once(), 0)  # not twice
        clock["now"] = SLOT - 50 * 60
        self.assertEqual(worker.run_once(), 0)
        self.assertEqual([m[1].startswith("Reminder") for m in mailer.sent], [True])
        self.assertEqual(inv.reminders, REMINDER_1H)

    def test_no_reminder_right_after_a_last_minute_invitation(self):
        clock, inv, mailer, worker = self.make(created_before_slot=20 * 60)
        clock["now"] = SLOT - 10 * 60
        self.assertEqual(worker.run_once(), 0)
        self.assertEqual(mailer.sent, [])

    def test_a_used_link_gets_no_reminder_and_a_failed_send_is_not_retried(self):
        clock, inv, mailer, worker = self.make(created_before_slot=3 * 86400)
        clock["now"] = SLOT - 50 * 60
        worker.mailer = FakeMailer(fail=True)
        self.assertEqual(worker.run_once(), 0)
        worker.mailer = mailer
        self.assertEqual(worker.run_once(), 0)  # claimed already: at most once, no spamming on a persistent failure
        inv.used = True
        clock["now"] = SLOT - 20 * 60
        self.assertEqual(worker.run_once(), 0)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class InviteEmailTests(unittest.TestCase):
    def invite(self, c, **extra):
        role = c.post("/roles", json={"job_description": JD, "title": "Backend engineer", "skills": ["python"]}).json()
        slot = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        return c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Rahul", "candidate_email": "rahul@example.com",
                                                                   "slot_start": slot, **extra})

    def test_the_invitation_is_emailed_and_the_link_is_still_returned(self):
        c = make_client()
        self.addCleanup(cleanup, c)
        mailer = FakeMailer()
        c.app.state.contexts["prod"].mailer = mailer
        self.assertTrue(c.get("/settings/defaults").json()["email_enabled"])
        r = self.invite(c).json()
        self.assertTrue(r["email"]["sent"])
        to, subject, text, ics = mailer.sent[0]
        self.assertEqual(to, "rahul@example.com")
        self.assertIn(r["link"], text)
        self.assertIn("BEGIN:VCALENDAR", ics)

    def test_the_recruiter_can_skip_the_email(self):
        c = make_client()
        self.addCleanup(cleanup, c)
        mailer = FakeMailer()
        c.app.state.contexts["prod"].mailer = mailer
        r = self.invite(c, send_email=False).json()
        self.assertEqual((r["email"]["sent"], mailer.sent), (False, []))

    def test_a_failed_email_does_not_block_the_invitation(self):
        c = make_client()
        self.addCleanup(cleanup, c)
        c.app.state.contexts["prod"].mailer = FakeMailer(fail=True)
        r = self.invite(c)
        self.assertEqual(r.status_code, 200)
        self.assertIn("not verified", r.json()["email"]["error"])
        self.assertTrue(r.json()["link"])

    def test_email_is_off_by_default(self):
        c = make_client()
        self.addCleanup(cleanup, c)
        self.assertFalse(c.get("/settings/defaults").json()["email_enabled"])
        self.assertEqual(self.invite(c).json()["email"], {"enabled": False, "sent": False, "error": None})


class SqlReminderTests(unittest.TestCase):
    def test_the_database_hands_each_reminder_to_exactly_one_caller(self):
        import shutil
        import tempfile
        from app.core.invites import Invitation
        from app.db import SqlInviteRepo, Store
        d = tempfile.mkdtemp(prefix="rem-")
        self.addCleanup(shutil.rmtree, d, True)
        store = Store("sqlite:///%s/t.db" % d, create_schema=True)
        store.add_role({"id": "r1", "title": "R", "skills": [], "settings": __import__("app.core.settings", fromlist=["Settings"]).Settings()})
        repo = SqlInviteRepo(store)
        repo.add(Invitation("i1", "r1", "Rahul", "r@example.com", SLOT, SLOT + 600, created_at=SLOT - 9 * 86400), "h1")
        self.assertEqual([i.id for i in repo.upcoming(SLOT - 3600, SLOT + 1)], ["i1"])
        self.assertTrue(repo.claim_reminder("i1", 1))
        self.assertFalse(repo.claim_reminder("i1", 1))
        self.assertTrue(repo.claim_reminder("i1", REMINDER_1H))  # the other reminder is separate
        self.assertEqual(repo.by_id("i1").reminders, 1 | REMINDER_1H)
        repo.mark_used("i1", "s1")
        self.assertEqual(repo.upcoming(SLOT - 3600, SLOT + 1), [])  # a used link needs no reminder
