"""What production needs: data that survives restarts, a demo sandbox that cannot touch production data, safe
concurrent requests, an audit trail and safe configuration. Set TEST_DATABASE_URL to run these on PostgreSQL."""
import json
import os
import threading
import unittest
from datetime import datetime, timezone

from helpers import HAVE_API, JD, agree, cleanup, make_client

if HAVE_API:
    from fastapi.testclient import TestClient
    from app.config import Config
    from app.main import create_app


def new_session(c, prefix="", overrides=None):
    role = c.post(prefix + "/roles", json={"job_description": JD, "title": "Backend", "skills": ["python", "sql"], "overrides": {"mcq_count": 0, "theory_count": 0, **(overrides or {})}}).json()  # these tests start at the spoken round
    now = datetime.now(timezone.utc).isoformat()
    inv = c.post("%s/roles/%s/invitations" % (prefix, role["id"]),
                 json={"candidate_name": "Rahul", "candidate_email": "r@example.com", "slot_start": now}).json()
    session = c.post(prefix + "/candidate/redeem", json={"token": inv["token"]}).json()
    agree(c, session["session_id"], prefix)
    return role, inv, session


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    # ---- data survives -----------------------------------------------------------------------
    def test_data_survives_a_restart_and_the_session_carries_on(self):
        _, _, session = new_session(self.c)
        sid = session["session_id"]
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        self.c.post(base + "/window")
        self.c.post(base + "/answer", json={"transcript": "first answer before the restart", "source": "typed"})
        self.c.post("/sessions/%s/events" % sid, json={"type": "tab_switch", "t": 3})

        restarted = make_client(data_dir=self.c.data_dir)  # a new process: new app, same database and folder
        self.addCleanup(cleanup, restarted)
        dash = restarted.get("/dashboard").json()
        self.assertEqual(dash["stats"]["candidates"], 1)
        row = dash["candidates"][0]
        self.assertEqual((row["name"], row["status"], row["interview"]["answered"]), ("Rahul", "interview", 1))
        detail = restarted.get("/sessions/%s/detail" % sid).json()
        self.assertEqual(detail["interview"]["turns"][0]["transcript"], "first answer before the restart")
        self.assertEqual(detail["integrity"]["counts"]["tab_switch"], 1)
        st = restarted.post("/sessions/%s/interview/window" % sid).json()  # the second question, still in order
        self.assertEqual((st["question_number"], st["phase"]), (2, "answering"))

    def test_redeem_saves_the_session_exactly_once(self):
        """redeem() commits in the middle of the request and the middleware commits again at the end: the second must insert nothing."""
        role = self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"]}).json()
        inv = self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Rahul", "candidate_email": "r@example.com",
                                                                      "slot_start": datetime.now(timezone.utc).isoformat()}).json()
        opened = self.c.post("/candidate/redeem", json={"token": inv["token"]}).json()  # no agreement given yet: the only write is the first save
        ctx = self.c.app.state.contexts["prod"]
        versions = ctx.store.session_versions()
        self.assertEqual(list(versions), [opened["session_id"]])
        self.assertEqual(versions[opened["session_id"]], 1)  # inserted once, not rewritten by the second commit
        self.assertEqual(self.c.get("/sessions/%s/progress" % opened["session_id"]).status_code, 200)

    def test_a_warning_is_logged_when_more_than_one_backend_process_is_configured(self):
        import logging
        from unittest import mock
        with mock.patch.dict("os.environ", {"WEB_CONCURRENCY": "4"}), self.assertLogs("screenkit", level=logging.WARNING) as logs:
            other = make_client()
            self.addCleanup(cleanup, other)
        self.assertTrue(any("Run ONE" in line for line in logs.output), logs.output)
        with mock.patch.dict("os.environ", {"WEB_CONCURRENCY": "1"}):
            quiet = make_client()
            self.addCleanup(cleanup, quiet)  # one process: no warning to look for, and no error

    def test_a_started_link_stays_closed_after_a_restart(self):
        _, inv, opened = new_session(self.c)
        sid = opened["session_id"]
        if self.c.post("/sessions/%s/mcq/start" % sid).status_code != 200:
            self.assertEqual(self.c.post("/sessions/%s/interview/start" % sid).status_code, 200)
        restarted = make_client(data_dir=self.c.data_dir)
        self.addCleanup(cleanup, restarted)
        self.assertEqual(restarted.post("/candidate/redeem", json={"token": inv["token"]}).status_code, 410)

    def test_a_link_opened_but_not_started_resumes_after_a_restart(self):
        _, inv, opened = new_session(self.c)
        restarted = make_client(data_dir=self.c.data_dir)
        self.addCleanup(cleanup, restarted)
        back = restarted.post("/candidate/redeem", json={"token": inv["token"]})
        self.assertEqual((back.status_code, back.json()["session_id"]), (200, opened["session_id"]))

    # ---- demo sandbox is separate --------------------------------------------------------------
    def test_demo_and_production_never_share_data(self):
        role, _, session = new_session(self.c)
        self.assertEqual(self.c.post("/demo/sandbox/seed").status_code, 200)
        demo = self.c.get("/demo/dashboard").json()
        prod = self.c.get("/dashboard").json()
        self.assertEqual((demo["stats"]["candidates"], prod["stats"]["candidates"]), (10, 1))
        self.assertEqual([r["name"] for r in prod["candidates"]], ["Rahul"])
        demo_sid = next(r["session_id"] for r in demo["candidates"] if r["name"] == "Priya Sharma")
        self.assertEqual(self.c.get("/sessions/%s/detail" % demo_sid).status_code, 404)  # production cannot see it
        self.assertEqual(self.c.get("/demo/sessions/%s/detail" % session["session_id"]).status_code, 404)  # nor the reverse
        self.c.post("/demo/sandbox/reset")  # clearing the sandbox leaves production alone
        self.assertEqual(self.c.get("/demo/dashboard").json()["stats"]["candidates"], 0)
        self.assertEqual(self.c.get("/dashboard").json()["stats"]["candidates"], 1)
        self.assertEqual(self.c.get("/sessions/%s/detail" % session["session_id"]).status_code, 200)

    def test_production_has_no_sandbox_tools(self):
        for path in ("/sandbox/seed", "/sandbox/reset", "/sandbox/candidate"):
            self.assertEqual(self.c.post(path).status_code, 404, path)

    def test_demo_invite_links_point_into_the_demo(self):
        made = self.c.post("/demo/sandbox/candidate").json()
        inv = self.c.post("/demo/roles", json={"job_description": JD, "title": "x", "skills": ["python"]}).json()
        link = self.c.post("/demo/roles/%s/invitations" % inv["id"],
                           json={"candidate_name": "A", "candidate_email": "a@b.co", "slot_start": datetime.now(timezone.utc).isoformat()}).json()["link"]
        self.assertIn("/demo/candidate/", link)
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": made["token"]}).status_code, 404)  # not valid in production

    def test_demo_can_be_switched_off_completely(self):
        off = make_client(DEMO_ENABLED="false")
        self.addCleanup(cleanup, off)
        self.assertEqual(off.get("/demo/dashboard").status_code, 404)
        self.assertEqual(off.post("/demo/sandbox/seed").status_code, 404)
        self.assertEqual(off.get("/dashboard").status_code, 200)

    def test_demo_starts_empty_after_every_restart(self):
        self.c.post("/demo/sandbox/seed")
        self.assertEqual(self.c.get("/demo/dashboard").json()["stats"]["candidates"], 10)
        restarted = make_client(data_dir=self.c.data_dir)
        self.addCleanup(cleanup, restarted)
        self.assertEqual(restarted.get("/demo/dashboard").json()["stats"]["candidates"], 0)

    # ---- safe under concurrency ----------------------------------------------------------------
    def test_simultaneous_updates_to_one_session_are_all_kept(self):
        _, _, session = new_session(self.c, overrides={"tab_switch_limit": 100})
        sid, n = session["session_id"], 24
        errors = []

        def hit():
            try:
                r = TestClient(self.c.app).post("/sessions/%s/events" % sid, json={"type": "tab_switch", "t": 1})
                if r.status_code != 200:
                    errors.append(r.status_code)
            except Exception as exc:  # pragma: no cover
                errors.append(repr(exc))

        threads = [threading.Thread(target=hit) for _ in range(n)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        counts = self.c.get("/sessions/%s/detail" % sid).json()["integrity"]["counts"]
        self.assertEqual(counts["tab_switch"], n)  # no update was lost

    def test_simultaneous_redeems_create_only_one_session(self):
        role = self.c.post("/roles", json={"job_description": JD, "title": "R", "skills": ["python"]}).json()
        inv = self.c.post("/roles/%s/invitations" % role["id"], json={
            "candidate_name": "A", "candidate_email": "a@b.co", "slot_start": datetime.now(timezone.utc).isoformat()}).json()
        results = []

        def redeem():
            results.append(TestClient(self.c.app).post("/candidate/redeem", json={"token": inv["token"]}).status_code)

        threads = [threading.Thread(target=redeem) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertIn(200, results)  # the first one opens the link; others that arrive once its session exists carry on with it
        self.assertTrue(set(results) <= {200, 410}, results)
        self.assertEqual(self.c.get("/dashboard").json()["stats"]["candidates"], 1)  # one session, not six

    def test_the_public_demo_throttles_its_expensive_actions(self):
        codes = [self.c.post("/demo/sandbox/candidate").status_code for _ in range(8)]
        self.assertEqual(codes[:6], [200] * 6)
        self.assertEqual(codes[6:], [429, 429])
        self.assertEqual(self.c.get("/demo/dashboard").status_code, 200)  # reading is not limited

    def test_oversized_requests_are_refused_up_front(self):
        r = self.c.post("/candidate/redeem", content=b"x" * 10, headers={"content-length": str(40 * 1024 * 1024)})
        self.assertEqual(r.status_code, 413)

    def test_responses_are_not_cached_and_carry_a_request_id(self):
        r = self.c.get("/dashboard")
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(len(r.headers["x-request-id"]), 12)
        self.assertEqual(self.c.get("/dashboard", headers={"X-Request-ID": "trace-me-123"}).headers["x-request-id"], "trace-me-123")

    # ---- operations ----------------------------------------------------------------------------
    def test_health_and_ready(self):
        self.assertEqual(self.c.get("/health").json(), {"status": "ok"})
        ready = self.c.get("/ready").json()
        self.assertEqual((ready["status"], ready["scopes"]), ("ready", ["demo", "prod"]))

    def test_staff_actions_are_in_the_audit_log(self):
        role, inv, session = new_session(self.c)
        sid = session["session_id"]
        self.c.post("/sessions/%s/decision" % sid, json={"decision": "hold", "reviewer": "Meera", "note": "wait"})
        for _ in range(5):
            self.c.post("/sessions/%s/events" % sid, json={"type": "tab_switch", "t": 1})
        self.c.post("/sessions/%s/integrity/reinstate" % sid, json={"reviewer": "Meera", "note": "checked the clip"})
        actions = [e["action"] for e in self.c.app.state.contexts["prod"].store.audit_entries()]
        for expected in ("role.create", "invitation.create", "decision.record", "integrity.reinstate"):
            self.assertIn(expected, actions)
        self.assertEqual(self.c.app.state.contexts["demo"].store.audit_entries(), [])  # the sandbox log is separate

    def test_server_errors_do_not_leak_details_and_do_not_save_half_done_work(self):
        _, _, session = new_session(self.c)
        sid = session["session_id"]
        self.c.post("/sessions/%s/interview/start" % sid)

        class Broken:
            name, version, is_placeholder = "broken", "1", False

            def score(self, *a):
                raise RuntimeError("secret internal detail")

        ctx = self.c.app.state.contexts["prod"]
        ctx.scorer = Broken()
        self.c.post("/sessions/%s/interview/window" % sid)
        self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "an answer", "source": "typed"})
        quiet = TestClient(self.c.app, raise_server_exceptions=False)
        r = quiet.post("/sessions/%s/scorecard/score" % sid)
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("secret", r.text)
        self.assertIsNone(self.c.get("/sessions/%s/scorecard" % sid).json().get("items"))  # nothing half-saved
        self.assertTrue(self.c.get("/sessions/%s/detail" % sid).json()["interview"]["turns"][0]["transcript"])  # earlier work kept


class ConfigTests(unittest.TestCase):
    GOOD = {"APP_ENV": "production", "DATABASE_URL": "postgresql://u:p@h/d", "SECRET_KEY": "k" * 40,
            "PISTON_URL": "http://piston:2000"}

    def test_production_refuses_unsafe_settings(self):
        with self.assertRaises(ValueError):
            Config.from_env({"APP_ENV": "production"})  # no database, no secret key
        with self.assertRaises(ValueError):
            Config.from_env({**self.GOOD, "DATABASE_URL": "sqlite:///x.db"})
        with self.assertRaises(ValueError):
            Config.from_env({**self.GOOD, "SECRET_KEY": "too short"})
        with self.assertRaises(ValueError):
            Config.from_env({**self.GOOD, "AUTH_DISABLED": "true"})
        with self.assertRaises(ValueError):
            Config.from_env({**self.GOOD, "COOKIE_SECURE": "false"})
        ok = Config.from_env({**self.GOOD, "DATABASE_URL": "postgres://u:p@h/d"})
        self.assertTrue(ok.production)
        self.assertTrue(ok.cookie_secure)  # on by default in production
        self.assertTrue(ok.database_url.startswith("postgresql+psycopg://"))

    def test_the_demo_is_off_in_production_unless_asked_for_and_on_in_development(self):
        self.assertFalse(Config.from_env(self.GOOD).demo_enabled)  # forgetting the setting must not publish the demo
        self.assertTrue(Config.from_env({**self.GOOD, "DEMO_ENABLED": "true"}).demo_enabled)
        self.assertFalse(Config.from_env({**self.GOOD, "DEMO_ENABLED": "false"}).demo_enabled)
        self.assertTrue(Config.from_env({"APP_ENV": "development"}).demo_enabled)
        self.assertTrue(Config.from_env({"APP_ENV": "test"}).demo_enabled)

    def test_production_needs_the_code_sandbox_unless_told_otherwise(self):
        no_sandbox = {k: v for k, v in self.GOOD.items() if k != "PISTON_URL"}
        with self.assertRaises(ValueError):
            Config.from_env(no_sandbox)  # would fall back to the local node runner
        with self.assertRaises(ValueError):
            Config.from_env({**no_sandbox, "CODE_RUNNER": "node"})
        accepted = Config.from_env({**no_sandbox, "CODE_RUNNER": "node", "ALLOW_UNSAFE_RUNNER": "true"})
        self.assertEqual(accepted.code_runner, "node")
        self.assertEqual(Config.from_env(self.GOOD).code_runner, "piston")  # chosen automatically when PISTON_URL is set
        with self.assertRaises(ValueError):
            Config.from_env({**self.GOOD, "CODE_RUNNER": "piston", "PISTON_URL": ""})
        with self.assertRaises(ValueError):
            Config.from_env({**self.GOOD, "CODE_RUNNER": "docker"})
        self.assertEqual(Config.from_env({"APP_ENV": "development"}).code_runner, "node")

    def test_unknown_environment_or_mfa_policy_is_refused(self):
        with self.assertRaises(ValueError):
            Config.from_env({"APP_ENV": "staging-ish"})
        with self.assertRaises(ValueError):
            Config.from_env({"MFA_POLICY": "sometimes"})

    @unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
    def test_production_will_not_start_on_an_unmigrated_database(self):
        import tempfile
        d = tempfile.mkdtemp()
        cfg = Config(env="production", database_url="sqlite:///" + os.path.join(d, "empty.db"), data_dir=d, demo_enabled=False,
                     frontend_url="http://x", cors_origins=(), secret_key="k" * 40, cookie_secure=True)
        with self.assertRaisesRegex(RuntimeError, "alembic upgrade head"):
            create_app(cfg)


if __name__ == "__main__":
    unittest.main()
