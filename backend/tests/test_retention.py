"""Retention and deletion: old recordings and records go, new ones stay, and a deletion request leaves nothing personal."""
import time
import unittest
from datetime import datetime, timezone

from helpers import HAVE_API, cleanup, make_client, JD, agree

if HAVE_API:
    from sqlalchemy import text
    from app import retention

H = {"X-Requested-With": "screenkit"}
DAY = 86400


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]

    def candidate(self, email, age_days=0, with_media=True):
        role = self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"], "overrides": {"mcq_count": 0, "theory_count": 0}}).json()
        inv = self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Someone Real", "candidate_email": email,
                          "slot_start": datetime.now(timezone.utc).isoformat()}).json()
        sid = self.c.post("/candidate/redeem", json={"token": inv["token"]}).json()["session_id"]
        agree(self.c, sid)
        self.c.post("/sessions/%s/interview/start" % sid)
        self.c.post("/sessions/%s/interview/window" % sid)
        self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "an answer", "source": "typed"})
        if with_media:
            self.c.put("/sessions/%s/video/0" % sid, content=b"VIDEO")
            self.c.put("/sessions/%s/interview/audio/0" % sid, content=b"AUDIO")
        with self.ctx.store.engine.begin() as conn:  # make the record look older
            conn.execute(text("UPDATE sessions SET created_at = :t WHERE id = :id"), {"t": time.time() - age_days * DAY, "id": sid})
        return sid

    def dashboard_names(self):
        return sorted(r["name"] for r in self.c.get("/dashboard").json()["candidates"])

    def test_old_recordings_are_removed_but_the_scores_stay(self):
        old, new = self.candidate("old@example.com", 90), self.candidate("new@example.com", 5)
        self.assertEqual(self.ctx.media.count_session(old), 2)
        dry = retention.purge_media(self.ctx, 60, dry_run=True)
        self.assertEqual((dry["sessions"], dry["files"], dry["dry_run"]), (1, 2, True))
        self.assertEqual(self.ctx.media.count_session(old), 2)  # a dry run removes nothing
        done = retention.purge_media(self.ctx, 60)
        self.assertEqual((done["sessions"], done["files"]), (1, 2))
        self.assertEqual((self.ctx.media.count_session(old), self.ctx.media.count_session(new)), (0, 2))
        self.assertEqual(self.c.get("/sessions/%s/detail" % old).status_code, 200)  # the record itself stays
        self.assertFalse(self.c.get("/sessions/%s/detail" % old).json()["video"]["available"])
        self.assertEqual(self.c.get("/sessions/%s/video" % old).status_code, 404)

    def test_old_records_are_removed_with_their_recordings_and_names(self):
        self.candidate("old@example.com", 400)
        keep = self.candidate("new@example.com", 10)
        self.assertEqual(retention.purge_records(self.ctx, 365, dry_run=True)["sessions"], 1)
        self.assertEqual(len(self.dashboard_names()), 2)
        retention.purge_records(self.ctx, 365)
        self.assertEqual(self.c.get("/dashboard").json()["stats"]["candidates"], 1)
        self.assertEqual(self.c.get("/sessions/%s/detail" % keep).status_code, 200)
        self.assertNotIn("old@example.com", str(self.ctx.invites.all()))

    def test_retention_can_be_switched_off(self):
        sid = self.candidate("old@example.com", 900)
        self.assertEqual(retention.purge_media(self.ctx, 0)["sessions"], 0)
        self.assertEqual(retention.purge_records(self.ctx, 0)["sessions"], 0)
        self.assertEqual(self.ctx.media.count_session(sid), 2)

    def test_a_deletion_request_erases_one_candidate_and_leaves_nothing_personal_in_the_audit_log(self):
        target = self.candidate("erase.me@example.com")
        other = self.candidate("keep.me@example.com")
        self.assertEqual(retention.sessions_for_email(self.ctx, " Erase.Me@Example.com "), [target])
        self.assertTrue(retention.delete_candidate(self.ctx, target, "admin@example.com"))
        self.assertFalse(retention.delete_candidate(self.ctx, target))  # nothing left to delete
        self.assertEqual(self.c.get("/sessions/%s/detail" % target).status_code, 404)
        self.assertEqual(self.ctx.media.count_session(target), 0)
        self.assertEqual(self.c.get("/sessions/%s/detail" % other).status_code, 200)
        audit = str(self.ctx.store.audit_entries(1000))
        for personal in ("erase.me@example.com", "keep.me@example.com", "Someone Real"):
            self.assertNotIn(personal, audit)
        self.assertIn("candidate.delete", audit)

    def test_only_an_admin_can_delete_a_candidate_through_the_api(self):
        locked = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, locked)
        lctx = locked.app.state.contexts["prod"]
        lctx.auth.create_user("boss@example.com", "Bo Boss", "admin", "a long and unusual passphrase")
        lctx.auth.create_user("rec@example.com", "Rex Rec", "recruiter", "a long and unusual passphrase")
        locked.post("/auth/login", json={"email": "boss@example.com", "password": "a long and unusual passphrase"})
        role = locked.post("/roles", json={"job_description": JD, "title": "R", "skills": ["python"]}, headers=H).json()
        inv = locked.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "A B", "candidate_email": "a@b.co",
                          "slot_start": datetime.now(timezone.utc).isoformat()}, headers=H).json()
        sid = locked.post("/candidate/redeem", json={"token": inv["token"]}).json()["session_id"]
        agree(locked, sid)
        rec = make_client(data_dir=locked.data_dir, AUTH_DISABLED="false")
        self.addCleanup(cleanup, rec)
        rec.post("/auth/login", json={"email": "rec@example.com", "password": "a long and unusual passphrase"})
        self.assertEqual(rec.delete("/admin/sessions/%s" % sid, headers=H).status_code, 403)
        self.assertEqual(locked.delete("/admin/sessions/%s" % sid, headers=H).json(), {"deleted": True})
        self.assertEqual(locked.delete("/admin/sessions/%s" % sid, headers=H).status_code, 404)
        self.assertEqual(locked.get("/dashboard").json()["stats"]["candidates"], 0)


if __name__ == "__main__":
    unittest.main()
