"""Who may call which endpoint (role-based access control), checked for every route in the app.

Each route is listed in exactly one group below. The test calls every route as an anonymous visitor, a signed-in "sme"
(a subject-matter expert who reviews questions), a recruiter and an admin, and checks who gets in and who is refused.

Adding an endpoint? Put it in the right group. A route missing from every group fails `test_every_route_is_classified`,
so an endpoint can never ship without someone deciding who may use it.
"""
import re
import unittest

from helpers import HAVE_API, cleanup, iter_routes, make_client

# Anyone, without signing in: health checks, sign-in itself, and the candidate's own screening (a candidate has no account;
# the one-time invitation link and the random session id are the key).
PUBLIC = {
    ("GET", "/health"), ("GET", "/ready"),
    ("POST", "/auth/login"), ("POST", "/auth/logout"),
    ("POST", "/candidate/redeem"),
    ("POST", "/sessions/{session_id}/setup"), ("GET", "/sessions/{session_id}/consent"), ("POST", "/sessions/{session_id}/consent"), ("GET", "/sessions/{session_id}/progress"),
    ("POST", "/sessions/{session_id}/mcq/start"), ("GET", "/sessions/{session_id}/mcq"),
    ("PUT", "/sessions/{session_id}/mcq/answer"), ("POST", "/sessions/{session_id}/mcq/submit"),
    ("POST", "/sessions/{session_id}/interview/start"), ("GET", "/sessions/{session_id}/interview"),
    ("POST", "/sessions/{session_id}/interview/window"), ("POST", "/sessions/{session_id}/interview/answer"),
    ("POST", "/sessions/{session_id}/interview/next"),
    ("PUT", "/sessions/{session_id}/interview/audio/{turn_index}"), ("GET", "/sessions/{session_id}/interview/voice/{turn_index}"),
    ("POST", "/sessions/{session_id}/events"),
    ("POST", "/sessions/{session_id}/coding/start"), ("GET", "/sessions/{session_id}/coding"),
    ("PUT", "/sessions/{session_id}/coding/code"), ("POST", "/sessions/{session_id}/coding/run"),
    ("PUT", "/sessions/{session_id}/coding/language"), ("PUT", "/sessions/{session_id}/coding/final"),
    ("POST", "/sessions/{session_id}/coding/submit"), ("POST", "/sessions/{session_id}/coding/input"),
    ("PUT", "/sessions/{session_id}/video/{seq}"),
    ("GET", "/sessions/{session_id}/interview/speech/{turn_index}"),
    ("GET", "/sessions/{session_id}/interview/speech/{turn_index}/{sentence}"),
    ("GET", "/sessions/{session_id}/interview/clip/{name}"),
    # same-person check (404 unless FACE_MATCH_ENABLED; test_face_check.py)
    ("PUT", "/sessions/{session_id}/identity/reference"), ("DELETE", "/sessions/{session_id}/identity/reference"), ("POST", "/sessions/{session_id}/identity/check"),
    ("PUT", "/sessions/{session_id}/identity/id-photo"),
}

# WebSocket routes (not called below; listed so a new one cannot appear unnoticed). The candidate's live listening is
# keyed by the session id and only works for the current question while its answer window is open (test_voice_pipeline.py).
PUBLIC_WEBSOCKETS = {"/sessions/{session_id}/interview/listen/{turn_index}"}

# Any signed-in staff account, whatever its role: its own account and two-step sign-in.
SIGNED_IN = {
    ("GET", "/auth/me"), ("POST", "/auth/change-password"),
    ("POST", "/auth/mfa/setup"), ("POST", "/auth/mfa/confirm"), ("POST", "/auth/mfa/disable"),
}

# Admins only: staff accounts, the audit log, deleting a candidate or a client, and importing, exporting or retiring questions.
ADMIN_ONLY = {
    ("GET", "/admin/users"), ("POST", "/admin/users"), ("PATCH", "/admin/users/{user_id}"),
    ("POST", "/admin/users/{user_id}/reset-password"), ("POST", "/admin/users/{user_id}/reset-mfa"),
    ("GET", "/admin/audit"), ("DELETE", "/admin/sessions/{session_id}"), ("PUT", "/settings/defaults"),
    ("DELETE", "/clients/{client_id}"),
    ("GET", "/question-bank/export"), ("POST", "/question-bank/import"), ("GET", "/question-bank/template"),
    ("GET", "/question-bank/coding/export"), ("POST", "/question-bank/coding/import"), ("GET", "/question-bank/coding/template"),
}

# Admins and SMEs (subject-matter experts): the question bank. An SME sees the questions and approves drafts; the handlers refuse
# an SME anything else (test_sme_can_only_approve_drafts below).
QUESTION_REVIEW = {
    ("GET", "/question-bank"), ("GET", "/question-bank/coding"),
    ("POST", "/question-bank/bulk-status"), ("POST", "/question-bank/{question_id}/status"),
    ("POST", "/question-bank/coding/bulk-status"), ("POST", "/question-bank/coding/{problem_id}/status"),
    ("PUT", "/question-bank/{question_id}/level"), ("PUT", "/question-bank/coding/{problem_id}/level"),
}

# Admins, recruiters and SMEs: the bank's counts (the role form shows them to recruiters, the question bank page to SMEs).
BANK_SUMMARY = {("GET", "/question-bank/summary")}

# Recruiters and admins: candidate data and the hiring work.
RECRUITER = {
    ("GET", "/settings/defaults"), ("GET", "/dashboard"),
    ("GET", "/clients/{client_id}/overview"), ("GET", "/clients/{client_id}/requirement-numbers"), ("PUT", "/clients/{client_id}/rounds"), ("PUT", "/invitations/{invitation_id}/journey/{round_id}"),
    ("GET", "/candidates"), ("GET", "/candidates/lookup"), ("GET", "/candidates/search"), ("POST", "/candidates"), ("PUT", "/candidates/{candidate_id}"),
    ("POST", "/candidates/{candidate_id}/resume"), ("GET", "/candidates/{candidate_id}/resume"), ("DELETE", "/candidates/{candidate_id}/resume"), ("GET", "/clients"), ("POST", "/clients"), ("PUT", "/clients/{client_id}"),
    ("POST", "/roles"), ("GET", "/roles"), ("GET", "/roles/{role_id}"), ("PUT", "/roles/{role_id}"),
    ("POST", "/roles/{role_id}/invitations"), ("POST", "/invitations/{invitation_id}/reschedule"), ("POST", "/resume/parse"),
    ("GET", "/sessions/{session_id}/detail"), ("GET", "/sessions/{session_id}/interview/transcript"),
    ("GET", "/sessions/{session_id}/interview/audio/{turn_index}"), ("GET", "/sessions/{session_id}/video"),
    ("GET", "/sessions/{session_id}/coding/report"), ("POST", "/sessions/{session_id}/integrity/reinstate"),
    ("GET", "/sessions/{session_id}/scorecard"), ("POST", "/sessions/{session_id}/scorecard/score"),
    ("POST", "/sessions/{session_id}/scorecard/override"), ("POST", "/sessions/{session_id}/decision"),
    ("GET", "/question-bank/coverage"), ("POST", "/question-bank/suggest-skills"),  # the role form
    ("POST", "/face-match/try"),  # camera test page (404 unless FACE_MATCH_ENABLED)
    # voice test page (404 unless the open voice pipeline / second-voice check is on; test_voice_test_page.py)
    ("GET", "/voice-test/status"), ("POST", "/voice-test/speech"), ("POST", "/voice-test/speech/{index}"),
    ("GET", "/voice-test/clip/{name}"), ("POST", "/voice-test/speakers"),
}

# Staff WebSockets: they check the sign-in cookie, role and Origin themselves (test_voice_test_page.py).
STAFF_WEBSOCKETS = {"/voice-test/listen"}

PASSWORD = "Rbac-Check-Long-Passphrase-41"
CSRF = {"X-Requested-With": "screenkit"}
REFUSED = (401, 403)


def routes(app):
    """Every (method, path) the app serves, except the /demo sandbox (open by design, fake data only)."""
    from fastapi.routing import APIRoute
    out = set()
    for path, r in iter_routes(app):
        if isinstance(r, APIRoute) and not path.startswith("/demo"):
            out |= {(m, path) for m in r.methods - {"HEAD", "OPTIONS"}}
    return out


def concrete(path):
    """Fill the path parameters with harmless values that match no real record."""
    return re.sub(r"\{(\w+)\}", lambda m: "0" if m.group(1) in ("turn_index", "seq", "sentence", "index") else "f" * 32, path)


@unittest.skipUnless(HAVE_API, "FastAPI is not installed")
class AccessControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        cls.anon = make_client(AUTH_DISABLED="false")
        auth = cls.anon.app.state.contexts["prod"].auth
        cls.clients = {}
        for role in ("admin", "recruiter", "sme"):
            auth.create_user("%s@example.com" % role, role.title() + " Tester", role, PASSWORD)
            c = TestClient(cls.anon.app)
            r = c.post("/auth/login", json={"email": "%s@example.com" % role, "password": PASSWORD})
            assert r.status_code == 200, (role, r.status_code, r.text)
            cls.clients[role] = c
        cls.all_routes = routes(cls.anon.app)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.anon)

    def call(self, client, method, path, headers=None):
        body = {} if method in ("POST", "PUT", "PATCH") else None
        return client.request(method, concrete(path), json=body, headers=headers or {})

    def test_every_route_is_classified(self):
        groups = [PUBLIC, SIGNED_IN, ADMIN_ONLY, QUESTION_REVIEW, BANK_SUMMARY, RECRUITER]
        listed = set().union(*groups)
        self.assertEqual(sum(len(g) for g in groups), len(listed), "a route is listed in more than one group")
        unclassified = sorted(self.all_routes - listed, key=lambda r: r[1])
        self.assertEqual(unclassified, [], "new routes: add each to PUBLIC, SIGNED_IN, ADMIN_ONLY, QUESTION_REVIEW, BANK_SUMMARY or RECRUITER in tests/test_rbac.py")
        stale = sorted(listed - self.all_routes, key=lambda r: r[1])
        self.assertEqual(stale, [], "routes listed here no longer exist: remove them from tests/test_rbac.py")

    def test_every_websocket_is_classified(self):
        from fastapi.routing import APIWebSocketRoute
        found = {p for p, r in iter_routes(self.anon.app) if isinstance(r, APIWebSocketRoute) and not p.startswith("/demo")}
        self.assertEqual(found, PUBLIC_WEBSOCKETS | STAFF_WEBSOCKETS,
                         "new WebSocket routes: decide who may use them and list them in PUBLIC_WEBSOCKETS or STAFF_WEBSOCKETS")

    def test_anonymous_reaches_only_public_routes(self):
        for method, path in sorted(self.all_routes, key=lambda r: r[1]):
            with self.subTest(route="%s %s" % (method, path)):
                status = self.call(self.anon, method, path).status_code
                if (method, path) in PUBLIC:
                    self.assertNotEqual(status, 401, "a public route asked for a sign-in")
                else:
                    self.assertEqual(status, 401, "reachable without signing in")

    def check_role(self, role, allowed):
        client = self.clients[role]
        for method, path in sorted(self.all_routes - PUBLIC, key=lambda r: r[1]):
            with self.subTest(role=role, route="%s %s" % (method, path)):
                status = self.call(client, method, path, CSRF).status_code
                if (method, path) in allowed:
                    self.assertNotIn(status, REFUSED, "%s was refused" % role)
                else:
                    self.assertEqual(status, 403, "%s got in" % role)

    def test_sme_reaches_only_the_question_bank_and_its_own_account(self):
        self.check_role("sme", SIGNED_IN | QUESTION_REVIEW | BANK_SUMMARY)

    def test_recruiter_reaches_candidate_work_but_not_admin_or_the_question_bank_pages(self):
        self.check_role("recruiter", SIGNED_IN | RECRUITER | BANK_SUMMARY)

    def test_admin_reaches_every_staff_route(self):
        self.check_role("admin", SIGNED_IN | RECRUITER | ADMIN_ONLY | QUESTION_REVIEW | BANK_SUMMARY)

    def _drafts(self, texts):
        """Admin imports questions (they arrive as drafts); returns their ids. The ids are new every time: the tests share one database."""
        import json
        import uuid
        tag = uuid.uuid4().hex[:6]
        rows = [{"id": "sme-%s-%d" % (tag, i), "type": "mcq", "skill": "rbacskill", "level": "L2", "text": t, "options": "Alpha|Beta|Gamma", "answer": "alpha"}
                for i, t in enumerate(texts)]
        r = self.clients["admin"].post("/question-bank/import", json={"format": "json", "content": json.dumps(rows)}, headers=CSRF)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["created"], len(texts), r.text)
        return [row["id"] for row in rows]

    def _status(self, role, qid):
        listing = self.clients[role].get("/question-bank", params={"skill": "rbacskill"}).json()["questions"]
        return {q["id"]: q["status"] for q in listing}[qid]

    def test_sme_can_only_approve_drafts(self):
        sme, admin = self.clients["sme"], self.clients["admin"]
        a, b, c = self._drafts(["Which statement about indexes is true? (a)", "Which statement about indexes is true? (b)", "Which statement about indexes is true? (c)"])
        # a draft can be approved
        r = sme.post("/question-bank/%s/status" % a, json={"status": "approved"}, headers=CSRF)
        self.assertEqual((r.status_code, self._status("admin", a)), (200, "approved"))
        # an approved question cannot be touched by an SME: not retired, not sent back, not "approved" again
        for status in ("retired", "draft", "in_review", "approved"):
            with self.subTest(status=status):
                r = sme.post("/question-bank/%s/status" % a, json={"status": status}, headers=CSRF)
                self.assertEqual((r.status_code, r.json()["detail"]["reason"]), (403, "sme_can_only_approve_drafts"))
        # a draft cannot be retired or sent to review by an SME either
        for status in ("retired", "in_review", "draft"):
            with self.subTest(status=status):
                r = sme.post("/question-bank/%s/status" % b, json={"status": status}, headers=CSRF)
                self.assertEqual(r.status_code, 403)
        self.assertEqual(self._status("admin", b), "draft")
        # a list: only the drafts in it change
        admin.post("/question-bank/%s/status" % c, json={"status": "retired"}, headers=CSRF)
        r = sme.post("/question-bank/bulk-status", json={"ids": [a, b, c], "status": "approved"}, headers=CSRF)
        self.assertEqual((r.status_code, r.json()["changed"]), (200, 1))
        self.assertEqual((self._status("admin", b), self._status("admin", c)), ("approved", "retired"))
        self.assertEqual(sme.post("/question-bank/bulk-status", json={"ids": [b], "status": "retired"}, headers=CSRF).status_code, 403)
        # an unknown question is "not found", not "forbidden"
        self.assertEqual(sme.post("/question-bank/nope/status", json={"status": "approved"}, headers=CSRF).status_code, 404)
        # an admin keeps full control
        r = admin.post("/question-bank/%s/status" % a, json={"status": "retired"}, headers=CSRF)
        self.assertEqual((r.status_code, self._status("admin", a)), (200, "retired"))

    def test_sme_can_correct_a_level_without_changing_the_status(self):
        sme, admin, rec = self.clients["sme"], self.clients["admin"], self.clients["recruiter"]
        (qid,) = [i for i in self._drafts(["Which statement about joins is true? (level)"])]
        admin.post("/question-bank/%s/status" % qid, json={"status": "approved"}, headers=CSRF)
        r = sme.put("/question-bank/%s/level" % qid, json={"level": 3}, headers=CSRF)
        self.assertEqual((r.status_code, r.json()["level"]), (200, 3))
        row = {q["id"]: q for q in sme.get("/question-bank", params={"skill": "rbacskill"}).json()["questions"]}[qid]
        self.assertEqual((row["level"], row["status"]), (3, "approved"))  # still approved
        for bad in (0, 4, 99):
            with self.subTest(level=bad):
                self.assertEqual(sme.put("/question-bank/%s/level" % qid, json={"level": bad}, headers=CSRF).status_code, 422)
        self.assertEqual(sme.put("/question-bank/nope/level", json={"level": 2}, headers=CSRF).status_code, 404)
        self.assertEqual(rec.put("/question-bank/%s/level" % qid, json={"level": 1}, headers=CSRF).status_code, 403)

    def test_sme_cannot_import_export_or_download_templates(self):
        sme = self.clients["sme"]
        for method, path in [("POST", "/question-bank/import"), ("GET", "/question-bank/export"), ("GET", "/question-bank/template"),
                             ("POST", "/question-bank/coding/import"), ("GET", "/question-bank/coding/export")]:
            with self.subTest(route="%s %s" % (method, path)):
                self.assertEqual(self.call(sme, method, path, CSRF).status_code, 403)

    def test_only_an_admin_can_delete_a_client(self):
        r = self.clients["admin"].post("/clients", json={"name": "Delete Me Ltd", "email": "", "status": "active"}, headers=CSRF)
        self.assertEqual(r.status_code, 200, r.text)
        cid = r.json()["id"]
        self.assertEqual(self.clients["recruiter"].delete("/clients/%s" % cid, headers=CSRF).status_code, 403)
        self.assertEqual(self.clients["admin"].delete("/clients/%s" % cid, headers=CSRF).status_code, 200)

    def test_staff_changes_need_the_csrf_header(self):
        for method, path in [("POST", "/roles"), ("POST", "/admin/users"), ("POST", "/sessions/{session_id}/decision")]:
            with self.subTest(route="%s %s" % (method, path)):
                r = self.call(self.clients["admin"], method, path)  # signed in, but no X-Requested-With header
                self.assertEqual((r.status_code, r.json()["detail"]["reason"]), (403, "missing_request_header"))


if __name__ == "__main__":
    unittest.main()
