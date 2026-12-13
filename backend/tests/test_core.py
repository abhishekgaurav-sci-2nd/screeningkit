import unittest
from datetime import datetime, timezone

from app.core.answer_window import AnswerWindow, CloseReason, WindowState
from app.core.ics import build_ics
from app.core.integrity import LOOKING_AWAY, TAB_SWITCH, IntegrityMonitor
from app.core.invites import InviteError, InviteService
from app.core.scoring import QuestionScore, band_for, build_scorecard
from dataclasses import replace

from app.core.serialize import settings_from_dict, settings_to_dict
from app.core.settings import BAND_NOTES, Settings, resolve


class SettingsTests(unittest.TestCase):
    def test_defaults_are_valid(self):
        Settings().validate()

    def test_override_applies_and_validates(self):
        s = resolve(Settings(), {"scenario_count": 4, "mcq_count": 2})
        self.assertEqual((s.scenario_count, s.mcq_count), (4, 2))
        self.assertEqual((Settings().mcq_count, Settings().theory_count, Settings().mcq_seconds), (3, 5, 900))  # the plan: 3 + 5 in 15 minutes
        self.assertEqual((Settings().scenario_count, Settings().scenario_window_seconds), (3, 300))  # three scenario questions of 5 minutes
        with self.assertRaises(ValueError):
            resolve(Settings(), {"scenario_count": 9})
        with self.assertRaises(ValueError):
            resolve(Settings(), {"question_count": 4})  # the old single-plan setting is gone
        with self.assertRaises(ValueError):
            resolve(Settings(), {"interview_mode": "bank"})  # the mode is chosen for each invitation, not kept in settings
        with self.assertRaises(ValueError):
            resolve(Settings(), {"nope": 1})
        with self.assertRaises(ValueError):
            resolve(Settings(), {"warning_seconds": 500})


class AnswerWindowTests(unittest.TestCase):
    def test_warning_then_hard_close_no_grace(self):
        w = AnswerWindow(60, warning_seconds=15)
        w.open(0)
        self.assertEqual(w.tick(10), [])
        self.assertEqual(w.tick(46), ["warning"])
        self.assertEqual(w.tick(50), [])  # warning fires once
        self.assertTrue(w.accepts_audio(59.9))
        self.assertFalse(w.accepts_audio(60))  # no grace period
        self.assertEqual(w.tick(60), ["closed"])
        self.assertEqual(w.close_reason, CloseReason.TIMEOUT)
        self.assertEqual(w.remaining(61), 0)

    def test_finish_early(self):
        w = AnswerWindow(60)
        w.open(0)
        w.finish_early(20)
        self.assertEqual(w.state, WindowState.CLOSED)
        self.assertEqual(w.close_reason, CloseReason.FINISHED_EARLY)
        self.assertFalse(w.accepts_audio(21))

    def test_pause_resumes_at_same_point(self):
        w = AnswerWindow(60, pause_max_seconds=120)
        w.open(0)
        self.assertTrue(w.pause(30))
        self.assertEqual(w.remaining(100), 30)  # frozen while paused
        self.assertFalse(w.accepts_audio(100))
        self.assertTrue(w.resume(100))
        self.assertEqual(w.remaining(100), 30)
        self.assertEqual(w.tick(130), ["closed"])

    def test_pause_budget_expires(self):
        w = AnswerWindow(60, pause_max_seconds=120)
        w.open(0)
        w.pause(10)
        self.assertEqual(w.tick(131), ["closed"])
        self.assertEqual(w.close_reason, CloseReason.PAUSE_EXPIRED)
        self.assertFalse(w.resume(140))

    def test_pause_budget_is_shared_across_pauses(self):
        w = AnswerWindow(600, pause_max_seconds=120)
        w.open(0)
        w.pause(10)
        w.resume(90)  # used 80
        self.assertTrue(w.pause(100))
        self.assertEqual(w.tick(141), ["closed"])  # only 40 left of the budget

    def test_extra_time_accommodation(self):
        w = AnswerWindow(100, extra_time_pct=25)
        self.assertEqual(w.open(0), 125)


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.m = IntegrityMonitor(Settings(looking_away_limit=3, tab_switch_limit=2))

    def test_time_away_is_logged_and_ten_seconds_ends_the_session(self):
        short = self.m.record("tab_away", 10, duration=8.5)
        self.assertEqual((short.counted, short.ended), (False, False))
        long = self.m.record("tab_away", 40, duration=10)
        self.assertEqual((long.counted, long.ended), (True, True))
        self.assertIn("10 seconds", long.message)
        self.assertEqual(self.m.ended_by, "tab_away")
        self.assertEqual([(e.type, e.duration, e.counted) for e in self.m.events], [("tab_away", 8.5, False), ("tab_away", 10, True)])
        self.m.reinstate("Sam", "network dropped", 50)  # a person can reinstate
        self.assertFalse(self.m.ended)

    def test_short_glance_not_counted(self):
        o = self.m.record(LOOKING_AWAY, 5, duration=1.0)
        self.assertFalse(o.counted)
        self.assertEqual(self.m.counts[LOOKING_AWAY], 0)

    def test_warn_without_counts_then_end_at_limit(self):
        o1 = self.m.record(LOOKING_AWAY, 5, 4)
        o2 = self.m.record(LOOKING_AWAY, 20, 4)
        o3 = self.m.record(LOOKING_AWAY, 40, 4)
        self.assertEqual((o1.count, o1.ended), (1, False))
        self.assertEqual(o2.message, "Warning: looking away from the screen was detected.")  # no count and no "session continues"
        fresh = IntegrityMonitor(Settings(looking_away_limit=3, tab_switch_limit=2))
        self.assertEqual(fresh.record(TAB_SWITCH, 45, 1).message, "Warning: leaving the test window was detected.")
        self.assertFalse(any(ch.isdigit() for ch in o2.message))
        self.assertTrue(o3.ended)
        self.assertTrue(self.m.ended)

    def test_tab_limit_independent(self):
        self.m.record(TAB_SWITCH, 1)
        o = self.m.record(TAB_SWITCH, 2)
        self.assertTrue(o.ended)
        self.assertEqual(self.m.counts[LOOKING_AWAY], 0)

    def test_events_after_end_are_logged_not_counted(self):
        self.m.record(TAB_SWITCH, 1)
        self.m.record(TAB_SWITCH, 2)
        o = self.m.record(TAB_SWITCH, 3)
        self.assertFalse(o.counted)
        self.assertEqual(len(self.m.events), 3)

    def test_logged_only_and_unknown(self):
        self.assertFalse(self.m.record("paste", 3).counted)
        with self.assertRaises(ValueError):
            self.m.record("mystery", 3)

    def test_clip_range(self):
        self.assertEqual(self.m.clip_range(5), (0.0, 15))
        self.assertEqual(self.m.clip_range(100), (90, 110))

    def test_reinstate_requires_note_and_ended(self):
        with self.assertRaises(ValueError):
            self.m.reinstate("meera", "ok", 1)  # not ended
        self.m.record(TAB_SWITCH, 1)
        self.m.record(TAB_SWITCH, 2)
        with self.assertRaises(ValueError):
            self.m.reinstate("meera", "  ", 3)
        rec = self.m.reinstate("meera", "Glare on glasses, confirmed on clip", 3)
        self.assertFalse(self.m.ended)
        self.assertEqual(rec["reason_ended"], TAB_SWITCH)
        self.assertEqual(self.m.counts[TAB_SWITCH], 0)

    def test_reinstate_can_be_disabled(self):
        m = IntegrityMonitor(Settings(tab_switch_limit=1, reinstate_allowed=False))
        m.record(TAB_SWITCH, 1)
        with self.assertRaises(PermissionError):
            m.reinstate("meera", "note", 2)


class ScoringTests(unittest.TestCase):
    def test_full_marks_is_100_strong(self):
        s = Settings()
        scores = [QuestionScore("q%d" % i, d, 4) for i, d in enumerate(s.dimensions)]
        card = build_scorecard(scores, s)
        self.assertEqual((card.total, card.band, card.coverage), (100.0, "Strong", 1.0))

    def test_partial_coverage_normalised(self):
        s = Settings()
        card = build_scorecard([QuestionScore("q1", "Debugging", 2), QuestionScore("q2", "Communication", 4)], s)
        self.assertEqual(card.total, 75.0)
        self.assertEqual(card.coverage, 0.33)
        self.assertEqual(card.band, "Good")

    def test_weights_and_review_flag(self):
        s = Settings()
        card = build_scorecard([QuestionScore("a", "Debugging", 4, weight=3), QuestionScore("b", "Debugging", 0, needs_review=True)], s)
        self.assertEqual(card.total, 75.0)
        self.assertTrue(card.needs_review)

    def test_validation_and_bands(self):
        s = Settings()
        with self.assertRaises(ValueError):
            build_scorecard([QuestionScore("a", "Nope", 1)], s)
        with self.assertRaises(ValueError):
            build_scorecard([QuestionScore("a", "Debugging", 9)], s)
        self.assertEqual(
            [band_for(t, s.bands) for t in (0, 49.9, 50, 69.9, 70, 89.9, 90, 100)],
            ["Weak", "Weak", "Average", "Average", "Good", "Good", "Strong", "Strong"])  # 90+ strong, 70-89 good, 50-69 average, below 50 weak
        self.assertEqual([n for _, n in s.bands], ["Strong", "Good", "Average", "Weak"])
        self.assertEqual(BAND_NOTES, {"Average": "Cannot be shared with the client", "Weak": "Reject"})
        self.assertEqual(settings_from_dict(settings_to_dict(replace(s, bands=((80, "Strong"), (60, "Good"), (40, "Borderline"), (0, "Weak"))))).bands, s.bands)  # a saved copy never keeps old bands


class EffectiveStatusTests(unittest.TestCase):
    """The time rule for a candidate who left without finishing."""

    def test_running_tests_become_incomplete_after_ninety_minutes_from_the_real_start(self):
        from app.core.status import effective_status, TEST_OVER_AFTER_SECONDS as limit
        start = 1_000_000.0
        for status in ("mcq", "interview", "coding"):
            self.assertEqual(effective_status(status, start, 0, None, start + limit - 1), status)
            self.assertEqual(effective_status(status, start, 0, None, start + limit + 1), "incomplete")
        self.assertEqual(effective_status("interview", start, 50, None, start + limit + 1), "interview")  # extra time moves it back
        self.assertEqual(effective_status("interview", start, 50, None, start + limit * 1.5 + 1), "incomplete")

    def test_an_opened_link_that_was_never_started_becomes_incomplete_after_the_window_and_a_grace_period(self):
        from app.core.status import effective_status, OPENED_GRACE_SECONDS as grace
        closes = 2_000_000.0
        self.assertEqual(effective_status("opened", None, 0, closes, closes + grace - 1), "opened")
        self.assertEqual(effective_status("opened", None, 0, closes, closes + grace + 1), "incomplete")

    def test_finished_and_ended_sessions_are_left_as_they_are(self):
        from app.core.status import effective_status
        for status in ("completed", "ended", "invited", "no_show"):
            self.assertEqual(effective_status(status, 1.0, 0, 2.0, 10 ** 9), status)


class InviteTests(unittest.TestCase):
    SLOT = 10_000.0

    def setUp(self):
        self.svc = InviteService(Settings())
        self.inv, self.token = self.svc.create("role1", "Rahul", "Rahul@Example.com", self.SLOT)

    def test_redeem_once_inside_window(self):
        got = self.svc.redeem(self.token, now=self.SLOT - 60)
        self.assertTrue(got.used)
        self.assertTrue(got.session_id)
        self.assertEqual(got.candidate_email, "rahul@example.com")
        with self.assertRaises(InviteError) as cm:
            self.svc.redeem(self.token, now=self.SLOT)
        self.assertEqual(cm.exception.reason, "already_used")

    def test_a_used_link_can_be_opened_again_only_while_the_test_has_not_started(self):
        first = self.svc.redeem(self.token, now=self.SLOT - 60)
        self.assertFalse(first.resumed)
        again = self.svc.redeem(self.token, now=self.SLOT, resume_if=lambda sid: sid == first.session_id)  # opened, not started
        self.assertEqual((again.session_id, again.resumed), (first.session_id, True))
        with self.assertRaises(InviteError) as started:  # a round has begun: closed
            self.svc.redeem(self.token, now=self.SLOT, resume_if=lambda sid: False)
        self.assertEqual(started.exception.reason, "already_used")
        with self.assertRaises(InviteError) as plain:  # no resume rule given: the old single-use behaviour
            self.svc.redeem(self.token, now=self.SLOT)
        self.assertEqual(plain.exception.reason, "already_used")

    def test_reopening_still_respects_the_time_window(self):
        self.svc.redeem(self.token, now=self.SLOT - 60)
        late = self.SLOT + self.svc.settings.join_late_seconds + 1
        with self.assertRaises(InviteError) as expired:
            self.svc.redeem(self.token, now=late, resume_if=lambda sid: True)
        self.assertEqual(expired.exception.reason, "expired")

    def test_the_link_works_from_five_minutes_before_to_fifteen_minutes_after_the_slot(self):
        for now, reason in ((self.SLOT - 301, "too_early"), (self.SLOT + 901, "expired")):  # 4:54:59 and 5:15:01 for a 5 pm slot
            with self.assertRaises(InviteError) as cm:
                self.svc.redeem(self.token, now=now)
            self.assertEqual(cm.exception.reason, reason)
            self.assertEqual((cm.exception.extra["slot_start"], cm.exception.extra["opens_at"], cm.exception.extra["closes_at"]),
                             (self.SLOT, self.SLOT - 300, self.SLOT + 900))  # the candidate's page can say when
        self.assertEqual(self.svc.window(self.inv), (self.SLOT - 300, self.SLOT + 900))
        self.assertEqual(self.svc.redeem(self.token, now=self.SLOT + 900).id, self.inv.id)  # 5:15 pm itself still works

    def test_a_candidate_who_did_not_join_can_be_given_a_new_time_and_a_new_link(self):
        later = self.SLOT + 86400
        new = self.svc.reschedule(self.inv.id, later, now=self.SLOT + 2000)
        self.assertNotEqual(new, self.token)
        again = self.svc.repo.by_id(self.inv.id)
        self.assertEqual((again.slot_start, again.expires_at, again.reminders, again.invite_sent_at), (later, later + 900, 0, None))
        with self.assertRaises(InviteError) as cm:
            self.svc.redeem(self.token, now=later)  # the old link is dead
        self.assertEqual(cm.exception.reason, "invalid")
        self.assertEqual(self.svc.redeem(new, now=later - 60).id, self.inv.id)
        with self.assertRaises(InviteError) as cm:
            self.svc.reschedule(self.inv.id, later + 1, now=later)  # it was used now
        self.assertEqual(cm.exception.reason, "already_used")

    def test_a_new_time_must_be_in_the_future(self):
        with self.assertRaises(ValueError):
            self.svc.reschedule(self.inv.id, self.SLOT - 3600, now=self.SLOT)

    def test_unknown_token(self):
        with self.assertRaises(InviteError) as cm:
            self.svc.redeem("not-a-token", now=self.SLOT)
        self.assertEqual(cm.exception.reason, "invalid")

    def test_resend_invalidates_old_link(self):
        new = self.svc.resend(self.inv.id)
        with self.assertRaises(InviteError):
            self.svc.redeem(self.token, now=self.SLOT)
        self.assertTrue(self.svc.redeem(new, now=self.SLOT).used)

    def test_token_not_stored_in_clear(self):
        self.assertNotIn(self.token, self.svc.repo._by_hash)

    def test_create_validation(self):
        with self.assertRaises(ValueError):
            self.svc.create("r", "x", "bad-email", self.SLOT)
        with self.assertRaises(ValueError):
            self.svc.create("r", "x", "a@b.com", self.SLOT, expires_at=self.SLOT - 1)


class IcsTests(unittest.TestCase):
    def test_ics_content(self):
        start = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
        ics = build_ics("uid-1", "Candidate screening, Backend role", "Join: https://x.test/c/abc\nGood luck", start,
                        now=datetime(2026, 11, 26, tzinfo=timezone.utc))
        self.assertIn("DTSTART:20261201T093000Z", ics)
        self.assertIn("DTEND:20261201T103000Z", ics)
        self.assertIn("SUMMARY:Candidate screening\\, Backend role", ics)
        self.assertIn("\\n", ics)
        self.assertTrue(ics.endswith("END:VCALENDAR\r\n"))
        for line in ics.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)

    def test_requires_timezone(self):
        with self.assertRaises(ValueError):
            build_ics("u", "s", "d", datetime(2026, 1, 1))


if __name__ == "__main__":
    unittest.main()
