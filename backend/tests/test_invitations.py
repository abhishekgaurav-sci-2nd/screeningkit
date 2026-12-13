"""The invitation lifecycle: the link window, the reminder, candidates who did not appear, and sending a new time."""
import unittest
from datetime import datetime, timedelta, timezone

from helpers import HAVE_API, JD, cleanup, make_client, agree


class FakeMailer:
    enabled = True

    def __init__(self):
        self.sent = []

    def send(self, to, subject, text, html, ics=None):
        self.sent.append({"to": to, "subject": subject, "text": text, "ics": ics})


def iso(delta):
    return (datetime.now(timezone.utc) + delta).isoformat()


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class InvitationLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.role = self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"]}).json()

    def invite(self, slot, **extra):
        self._people = getattr(self, "_people", 0) + 1  # a different person each time: the same email cannot be on one requirement twice
        r = self.c.post("/roles/%s/invitations" % self.role["id"], json={"candidate_name": "Rahul", "candidate_email": "rahul%d@example.com" % self._people,
                                                                         "slot_start": slot, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def row(self, invitation_id):
        return next(r for r in self.c.get("/dashboard").json()["candidates"] if r["invitation_id"] == invitation_id)

    def test_the_link_is_not_open_early_and_a_late_candidate_sees_when_it_closed(self):
        early = self.c.post("/candidate/redeem", json={"token": self.invite(iso(timedelta(hours=2)))["token"]})
        self.assertEqual((early.status_code, early.json()["detail"]["reason"]), (403, "too_early"))
        self.assertIn("opens_at", early.json()["detail"])
        late = self.c.post("/candidate/redeem", json={"token": self.invite(iso(-timedelta(minutes=16)))["token"]})  # slot was 16 minutes ago
        d = late.json()["detail"]
        self.assertEqual((late.status_code, d["reason"]), (410, "expired"))
        self.assertAlmostEqual(d["closes_at"] - d["slot_start"], 900, delta=1)  # it worked until 15 minutes after the start
        self.assertAlmostEqual(d["slot_start"] - d["opens_at"], 300, delta=1)  # and opened 5 minutes before
        inside = self.c.post("/candidate/redeem", json={"token": self.invite(iso(-timedelta(minutes=14)))["token"]})
        self.assertEqual(inside.status_code, 200)  # 14 minutes after the start is still inside the window

    def test_a_candidate_who_did_not_join_shows_as_did_not_appear_with_the_time_the_invite_was_sent(self):
        mailer = FakeMailer()
        self.ctx.mailer = mailer
        coming = self.invite(iso(timedelta(hours=3)))
        missed = self.invite(iso(-timedelta(hours=2)))
        self.assertEqual((self.row(coming["invitation_id"])["status"], self.row(missed["invitation_id"])["status"]), ("invited", "no_show"))
        row = self.row(missed["invitation_id"])
        self.assertTrue(row["invite_sent_at"])  # the email went out, so the recruiter can see the link was sent
        by = {x["status"]: x["count"] for x in self.c.get("/dashboard").json()["status_breakdown"]}
        self.assertEqual((by["invited"], by["no_show"]), (1, 1))

    def test_without_email_the_row_says_the_link_was_not_emailed(self):
        missed = self.invite(iso(-timedelta(hours=2)))
        row = self.row(missed["invitation_id"])
        self.assertEqual((row["status"], row["invite_sent_at"]), ("no_show", None))

    def test_a_candidate_who_joined_in_time_is_never_a_no_show_even_after_the_window(self):
        token = self.invite(iso(-timedelta(minutes=5)))["token"]
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": token}).status_code, 200)
        self.assertEqual(self.c.get("/dashboard").json()["candidates"][0]["status"], "opened")  # opened the link: not "in progress" yet

    def test_a_candidate_goes_from_link_opened_to_in_test_only_when_a_round_starts(self):
        token = self.invite(iso(-timedelta(minutes=1)))["token"]
        before = self.c.get("/candidates").json()["candidates"][0]
        self.assertEqual((before["status"], before["status_label"]), ("invited", "Invited"))
        sid = self.c.post("/candidate/redeem", json={"token": token}).json()["session_id"]
        opened = self.c.get("/candidates").json()["candidates"][0]
        self.assertEqual((opened["status"], opened["status_label"]), ("link_opened", "Link opened"))
        stats = self.c.get("/dashboard").json()["stats"]
        self.assertEqual(stats["in_progress"], 0)  # a link that was only opened is not a test in progress
        agree(self.c, sid)
        if self.c.post("/sessions/%s/mcq/start" % sid).status_code != 200:
            self.c.post("/sessions/%s/interview/start" % sid)
        running = self.c.get("/candidates").json()["candidates"][0]
        self.assertEqual((running["status"], running["status_label"]), ("in_test", "Test in progress"))
        self.assertEqual(self.c.get("/dashboard").json()["stats"]["in_progress"], 1)

    def test_progress_tells_the_page_where_to_carry_on_and_logs_a_reload_once(self):
        token = self.invite(iso(-timedelta(minutes=1)))["token"]
        sid = self.c.post("/candidate/redeem", json={"token": token}).json()["session_id"]
        first = self.c.get("/sessions/%s/progress" % sid).json()
        self.assertEqual((first["stage"], first["consented"], first["ended"]), ("welcome", False, False))
        agree(self.c, sid)
        if self.c.post("/sessions/%s/mcq/start" % sid).status_code != 200:
            self.c.post("/sessions/%s/interview/start" % sid)
        back = self.c.get("/sessions/%s/progress" % sid).json()
        self.assertIn(back["stage"], ("mcq", "interview"))  # carries on in the round that was running
        self.c.get("/sessions/%s/progress" % sid)  # a second load a moment later is the same reload
        events = [e["type"] for e in self.c.get("/sessions/%s/detail" % sid).json()["integrity"]["events"]]
        self.assertEqual(events.count("page_reloaded"), 1)
        self.assertEqual(self.c.get("/sessions/unknown/progress").status_code, 404)

    def test_a_new_date_and_time_sends_a_new_link_and_the_old_one_stops_working(self):
        mailer = FakeMailer()
        self.ctx.mailer = mailer
        missed = self.invite(iso(-timedelta(hours=2)))
        new_slot = iso(timedelta(days=1))
        r = self.c.post("/invitations/%s/reschedule" % missed["invitation_id"], json={"slot_start": new_slot})
        self.assertEqual(r.status_code, 200, r.text)
        out = r.json()
        self.assertNotEqual(out["token"], missed["token"])
        self.assertTrue(out["email"]["sent"])
        self.assertIn("New time for your technical screening", mailer.sent[-1]["subject"])
        self.assertIn(out["link"], mailer.sent[-1]["text"])
        self.assertIn("BEGIN:VCALENDAR", mailer.sent[-1]["ics"])
        row = self.row(missed["invitation_id"])
        self.assertEqual(row["status"], "invited")  # back in the pipeline for the new slot
        self.assertAlmostEqual(row["slot_start"], datetime.fromisoformat(new_slot).timestamp(), delta=1)
        old = self.c.post("/candidate/redeem", json={"token": missed["token"]})
        self.assertEqual((old.status_code, old.json()["detail"]["reason"]), (404, "invalid"))
        audit = [a for a in self.ctx.store.audit_entries() if a["action"] == "invitation.reschedule"]
        self.assertEqual(len(audit), 1)
        self.assertNotIn("rahul", str(audit))  # ids only

    def test_a_new_time_can_also_be_shared_by_hand_when_email_is_off(self):
        missed = self.invite(iso(-timedelta(hours=2)))
        out = self.c.post("/invitations/%s/reschedule" % missed["invitation_id"], json={"slot_start": iso(timedelta(days=1))}).json()
        self.assertEqual((out["email"]["enabled"], out["email"]["sent"]), (False, False))
        self.assertIn("/candidate/", out["link"])

    def test_the_new_link_opens_five_minutes_before_the_new_time(self):
        missed = self.invite(iso(-timedelta(hours=2)))
        out = self.c.post("/invitations/%s/reschedule" % missed["invitation_id"], json={"slot_start": iso(timedelta(hours=1))}).json()
        token = out["link"].rsplit("/", 1)[1]
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": token}).status_code, 403)  # an hour early

    def test_a_joined_candidate_unknown_invitation_and_a_past_time_are_refused(self):
        joined = self.invite(iso(timedelta(minutes=1)))
        self.c.post("/candidate/redeem", json={"token": joined["token"]})
        r = self.c.post("/invitations/%s/reschedule" % joined["invitation_id"], json={"slot_start": iso(timedelta(days=1))})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.c.post("/invitations/nope/reschedule", json={"slot_start": iso(timedelta(days=1))}).status_code, 404)
        missed = self.invite(iso(-timedelta(hours=2)))
        self.assertEqual(self.c.post("/invitations/%s/reschedule" % missed["invitation_id"], json={"slot_start": iso(-timedelta(hours=1))}).status_code, 422)
        self.assertEqual(self.row(missed["invitation_id"])["status"], "no_show")  # nothing changed

    def test_the_invitation_email_states_the_link_window(self):
        mailer = FakeMailer()
        self.ctx.mailer = mailer
        slot = datetime(2030, 1, 1, 17, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))  # 5 pm in India
        self.invite(slot.isoformat())
        text = mailer.sent[0]["text"]
        self.assertIn("Tuesday 1 January 2030, 5:00 PM IST", text)
        self.assertIn("4:55 PM to 5:15 PM IST", text)  # a 5 pm slot: the link works from 4:55 pm until 5:15 pm
        self.assertIn("works once", text)
        self.assertNotIn("UTC", text)
        self.assertIn("5:00 PM IST", mailer.sent[0]["ics"])  # the calendar entry says the time in IST too
