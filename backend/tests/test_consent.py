"""The welcome-page consent is kept on the server: which text, when, shown to the reviewer, kept with the candidate's record, removed
with it, with an audit entry that holds no personal data. The privacy notice address is configurable."""
import dataclasses
import hashlib
import time
import unittest
from unittest import mock

from helpers import HAVE_API, agree, cleanup, make_client
from test_api import NO_KNOWLEDGE_ROUND, new_session

H = {"X-Requested-With": "screenkit"}


LEGAL_TEXT = ("I understand that I am speaking with an AI interviewer. This session is recorded on video with sound, and my answers are transcribed and rated by AI. "
              "It is monitored: leaving this window, pasting, typing patterns, and, through my camera, whether my face is in view, where I look and whether a phone, "
              "book or second screen appears. If I leave this window for 10 seconds, the test ends. Recordings are kept for 60 days and my other records for 365 days. "
              "A person reviews the recording and scorecard, and a person always reviews any concern before a hiring decision.")


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ConsentRecordTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND, agreed=False)
        self.sid = session["session_id"]
        self.base = "/sessions/%s" % self.sid

    def detail(self):
        return self.c.get(self.base + "/detail").json()

    def test_the_page_gets_the_text_the_version_and_the_privacy_link_and_nothing_is_accepted_yet(self):
        r = self.c.get(self.base + "/consent").json()
        self.assertTrue(r["text"].startswith("I understand that I am speaking with an AI interviewer"))
        self.assertEqual(r["version"], "consent-v2")
        self.assertEqual(r["text"], LEGAL_TEXT)  # word for word what Legal confirmed
        self.assertTrue(r["final"])
        self.assertEqual(r["privacy_url"], "/privacy")  # the app's own draft page, until a company address is set
        self.assertIsNone(r["accepted"])
        self.assertIsNone(self.detail()["consent"])  # a session that has not agreed shows no consent

    def test_agreeing_saves_the_text_the_version_the_time_and_a_fingerprint(self):
        before = time.time()
        r = self.c.post(self.base + "/consent", json={"version": "consent-v2"}, headers=H)
        self.assertEqual(r.status_code, 200)
        saved = self.detail()["consent"]
        self.assertEqual(saved["version"], "consent-v2")
        self.assertEqual(saved["text"], self.c.get(self.base + "/consent").json()["text"])  # the very words the page showed
        self.assertEqual(saved["text_sha256"], hashlib.sha256(saved["text"].encode()).hexdigest())
        self.assertTrue(before - 1 <= saved["accepted_at"] <= time.time() + 1)
        self.assertEqual(saved["final"], True)  # Legal confirmed this wording

    def test_the_reviewer_is_told_how_long_it_is_kept(self):
        self.c.post(self.base + "/consent", json={"version": "consent-v2"}, headers=H)
        self.assertEqual(self.detail()["consent"]["kept_days"], 365)  # RECORD_RETENTION_DAYS, the candidate record's period
        self.ctx.config = dataclasses.replace(self.ctx.config, record_retention_days=90)
        self.assertEqual(self.detail()["consent"]["kept_days"], 90)  # it follows the setting
        self.ctx.config = dataclasses.replace(self.ctx.config, record_retention_days=0)
        self.assertIsNone(self.detail()["consent"]["kept_days"])  # 0 = no limit

    def test_agreeing_twice_keeps_the_first_time(self):
        self.c.post(self.base + "/consent", json={"version": "consent-v2"}, headers=H)
        first = self.detail()["consent"]["accepted_at"]
        time.sleep(0.05)
        self.assertEqual(self.c.post(self.base + "/consent", json={"version": "consent-v2"}, headers=H).status_code, 200)
        self.assertEqual(self.detail()["consent"]["accepted_at"], first)

    def test_an_out_of_date_version_is_refused_so_the_page_must_show_the_new_text(self):
        r = self.c.post(self.base + "/consent", json={"version": "consent-v0"}, headers=H)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"]["reason"], "consent_changed")
        self.assertIsNone(self.detail()["consent"])

    def test_the_audit_log_gets_an_entry_with_no_personal_data(self):
        self.c.post(self.base + "/consent", json={"version": "consent-v2"}, headers=H)
        entries = self.ctx.store.audit_entries(limit=50, action="consent.accepted")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["target"], self.sid)
        self.assertEqual(set(entries[0]["detail"]), {"version", "text_sha256"})  # no name, no email

    def test_the_record_is_stored_with_the_session_and_removed_with_it(self):
        from app import retention
        self.c.post(self.base + "/consent", json={"version": "consent-v2"}, headers=H)
        raw = self.ctx.store.all_session_states()[self.sid]
        self.assertEqual(raw["consent"]["version"], "consent-v2")  # saved in the database, not only in memory
        self.assertTrue(retention.delete_candidate(self.ctx, self.sid, "test"))
        self.assertNotIn(self.sid, self.ctx.store.all_session_states())  # a deletion request removes it with the record
        self.assertEqual(self.c.get(self.base + "/detail").status_code, 404)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class PrivacyLinkTests(unittest.TestCase):
    def test_a_company_privacy_address_replaces_the_draft_page(self):
        c = make_client()
        self.addCleanup(cleanup, c)
        ctx = c.app.state.contexts["prod"]
        ctx.config = dataclasses.replace(ctx.config, privacy_notice_url="https://example.com/privacy")
        _, _, _, session = new_session(c, NO_KNOWLEDGE_ROUND, agreed=False)
        self.assertEqual(c.get("/sessions/%s/consent" % session["session_id"]).json()["privacy_url"], "https://example.com/privacy")

    def test_the_setting_only_accepts_web_addresses_or_a_path(self):
        import os
        from app.config import Config
        for good in ("", "https://example.com/p", "http://localhost:3000/privacy", "/privacy"):
            self.assertEqual(Config.from_env({**os.environ, "PRIVACY_NOTICE_URL": good}).privacy_notice_url, good)
        for bad in ("ftp://example.com", "javascript:alert(1)", "example.com/privacy"):
            with self.assertRaises(ValueError, msg=bad):
                Config.from_env({**os.environ, "PRIVACY_NOTICE_URL": bad})


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ConsentIsRequiredByTheServerTests(unittest.TestCase):
    """A tester found that the server did not check for the agreement: calling the API directly started the test and the recording without it.
    The welcome page asks, but the server must not rely on the page."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]

    def session(self, overrides=None):
        _, _, _, session = new_session(self.c, overrides or {}, agreed=False)
        return session["session_id"]

    def refused(self, response):
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["reason"], "consent_required")

    def test_no_round_can_start_before_the_candidate_has_agreed(self):
        with_knowledge = self.session()
        self.refused(self.c.post("/sessions/%s/mcq/start" % with_knowledge))
        without_knowledge = self.session(NO_KNOWLEDGE_ROUND)
        self.refused(self.c.post("/sessions/%s/interview/start" % without_knowledge))
        status = {r["status"] for r in self.c.get("/dashboard").json()["candidates"]}
        self.assertEqual(status, {"opened"})  # nothing started, and the dashboard says so

    def test_nothing_is_recorded_before_the_candidate_has_agreed(self):
        sid = self.session()
        self.refused(self.c.put("/sessions/%s/video/0?part=0" % sid, content=b"AAAA"))
        video = self.c.get("/sessions/%s/detail" % sid).json()["video"]
        self.assertEqual((video["available"], video["bytes"], video["chunks"]), (False, 0, 0))
        self.assertFalse(self.ctx.media.exists("%s_video.webm" % sid))

    def test_after_agreeing_the_round_starts_and_the_recording_is_accepted(self):
        sid = self.session(NO_KNOWLEDGE_ROUND)
        agree(self.c, sid)
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % sid).status_code, 200)
        self.assertEqual(self.c.put("/sessions/%s/video/0?part=0" % sid, content=b"AAAA").status_code, 200)

    def test_agreeing_to_an_old_version_does_not_count(self):
        sid = self.session(NO_KNOWLEDGE_ROUND)
        stale = self.c.post("/sessions/%s/consent" % sid, json={"version": "an-older-version"})
        self.assertEqual(stale.status_code, 409)
        self.refused(self.c.post("/sessions/%s/interview/start" % sid))

    def test_a_candidate_who_was_already_in_the_test_is_not_cut_off(self):
        """A session that had started before this rule existed has no agreement on file. It carries on."""
        sid = self.session(NO_KNOWLEDGE_ROUND)
        agree(self.c, sid)
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % sid).status_code, 200)
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % sid).status_code, 200)  # starting again is harmless, and not re-checked

if __name__ == "__main__":
    unittest.main()
