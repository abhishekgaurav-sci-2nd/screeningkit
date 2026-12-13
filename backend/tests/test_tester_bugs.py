"""Bugs a tester found (BUG-06 to BUG-14, BUG-36, BUG-39; BUG-15 is in test_clients), each with a test that fails without its fix."""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from helpers import HAVE_API, JD, cleanup, make_client
from test_api import NO_KNOWLEDGE_ROUND, new_session

H = {"X-Requested-With": "screenkit"}
PW = "a long and unusual passphrase"


def iso(delta):
    return (datetime.now(timezone.utc) + delta).isoformat()


def fake_request(peer, forwarded=None):
    headers = {"x-forwarded-for": forwarded} if forwarded is not None else {}
    return SimpleNamespace(client=SimpleNamespace(host=peer) if peer is not None else None, headers=headers)


class ClientAddressTests(unittest.TestCase):
    """BUG-06: the sign-in limit counts attempts per address, and the address must not be one the caller picked."""

    def test_a_direct_visitor_cannot_choose_their_address(self):
        from app.clientip import client_ip
        self.assertEqual(client_ip(fake_request("8.8.8.8", "1.2.3.4")), "8.8.8.8")  # a public peer: the header is theirs, so ignored

    def test_behind_our_proxy_the_address_our_proxy_saw_is_used_not_the_first_one(self):
        from app.clientip import client_ip
        self.assertEqual(client_ip(fake_request("10.0.0.2", "6.6.6.6, 93.184.216.34")), "93.184.216.34")  # the caller added 6.6.6.6 in front
        self.assertEqual(client_ip(fake_request("127.0.0.1", "6.6.6.6, 93.184.216.34, 10.0.0.9")), "93.184.216.34")  # more of our proxies on the right
        self.assertEqual(client_ip(fake_request("10.0.0.2", "93.184.216.34")), "93.184.216.34")  # one proxy, as in production

    def test_edges(self):
        from app.clientip import client_ip
        self.assertEqual(client_ip(fake_request("10.0.0.2", "10.1.1.1")), "10.1.1.1")  # someone on the internal network
        self.assertEqual(client_ip(fake_request("10.0.0.2")), "10.0.0.2")  # no header
        self.assertEqual(client_ip(fake_request(None)), "unknown")
        self.assertEqual(client_ip(fake_request("10.0.0.2", "not-an-address, 93.184.216.34")), "93.184.216.34")

    @unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
    def test_changing_the_forwarded_header_does_not_reset_the_sign_in_limit(self):
        c = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, c)
        codes = [c.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong password here"},
                        headers={"X-Forwarded-For": "10.9.%d.%d" % (i // 250, i % 250)}).status_code for i in range(40)]
        self.assertIn(429, codes)  # every attempt claimed a different address, and was still counted together


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class InputLimitTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def session(self):
        _, _, _, ses = new_session(self.c, NO_KNOWLEDGE_ROUND)
        sid = ses["session_id"]
        self.c.post("/sessions/%s/interview/start" % sid)
        self.c.post("/sessions/%s/interview/window" % sid)
        return sid

    def test_a_spoken_answer_has_a_size_limit(self):  # BUG-07
        sid = self.session()
        huge = self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "word " * 5000, "source": "speech"}, headers=H)  # 25,000 characters
        self.assertEqual(huge.status_code, 422)
        ok = self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "a normal answer " * 100, "source": "speech"}, headers=H)
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_event_times_must_be_real_times(self):  # BUG-39
        sid = self.session()
        url = "/sessions/%s/events" % sid
        for bad in (-1, 86401, 1e12):
            self.assertEqual(self.c.post(url, json={"type": "paste", "t": bad}).status_code, 422, bad)
        self.assertEqual(self.c.post(url, content=b'{"type": "paste", "t": NaN}', headers={"Content-Type": "application/json"}).status_code, 422)
        self.assertEqual(self.c.post(url, json={"type": "paste", "t": 12.5}).status_code, 200)

    def test_the_answer_count_does_not_include_empty_answers(self):  # BUG-36
        sid = self.session()
        self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "", "source": "speech"}, headers=H)  # nothing said
        detail = self.c.get("/sessions/%s/detail" % sid).json()
        self.assertEqual(detail["interview"]["answered"], 0)
        self.assertTrue(detail["interview"]["turns"][0]["no_response"])
        self.c.post("/sessions/%s/interview/window" % sid)
        self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "a real answer with words", "source": "speech"}, headers=H)
        self.assertEqual(self.c.get("/sessions/%s/detail" % sid).json()["interview"]["answered"], 1)
        row = next(r for r in self.c.get("/dashboard").json()["candidates"] if r["session_id"] == sid)
        self.assertEqual(row["interview"]["answered"], 1)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ReviewerNameTests(unittest.TestCase):
    """BUG-08: a decision belongs to the signed-in person. A name typed into the request is not trusted, and cannot be blank."""

    def setUp(self):
        self.c = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.ctx.auth.create_user("ada@example.com", "Ada Admin", "admin", PW)
        self.assertEqual(self.c.post("/auth/login", json={"email": "ada@example.com", "password": PW}).status_code, 200)
        client = self.c.post("/clients", json={"name": "Acme", "email": "", "status": "active"}, headers=H).json()
        role = self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"], "client_id": client["id"],
                                           "overrides": NO_KNOWLEDGE_ROUND}, headers=H).json()
        inv = self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Rahul", "candidate_email": "r@example.com",
                                                                      "link_mode": "open", "send_email": False}, headers=H).json()
        self.sid = self.c.post("/candidate/redeem", json={"token": inv["token"]}).json()["session_id"]

    def test_the_account_name_is_recorded_whatever_name_is_typed(self):
        for typed in ("Someone Else", "", "   "):
            r = self.c.post("/sessions/%s/decision" % self.sid, json={"decision": "advance", "reviewer": typed, "note": "ok"}, headers=H)
            self.assertEqual(r.status_code, 200, r.text)
        reviewers = {d["reviewer"] for d in self.c.get("/sessions/%s/scorecard" % self.sid).json()["decisions"]}
        self.assertEqual(reviewers, {"Ada Admin"})


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ReviewerNameWithoutAccountsTests(unittest.TestCase):
    def test_without_accounts_a_blank_name_is_refused(self):
        c = make_client()  # development and tests: nobody is signed in, so the typed name is used
        self.addCleanup(cleanup, c)
        _, _, _, ses = new_session(c, NO_KNOWLEDGE_ROUND)
        sid = ses["session_id"]
        for blank in ("", "   "):
            self.assertEqual(c.post("/sessions/%s/decision" % sid, json={"decision": "advance", "reviewer": blank}, headers=H).status_code, 422)
        self.assertEqual(c.post("/sessions/%s/decision" % sid, json={"decision": "advance", "reviewer": "Meera"}, headers=H).status_code, 200)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class InvitationRuleTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client(ALLOW_PAST_SLOTS="false")
        self.addCleanup(cleanup, self.c)
        self.client = self.c.post("/clients", json={"name": "Acme", "email": "", "status": "active"}).json()
        self.role = self.make_role()

    def make_role(self, **extra):
        return self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"], "client_id": self.client["id"], **extra}).json()

    def invite(self, role=None, **extra):
        body = {"candidate_name": "Asha Rao", "candidate_email": "asha@example.com", "link_mode": "open", "send_email": False, **extra}
        return self.c.post("/roles/%s/invitations" % (role or self.role)["id"], json=body)

    def test_no_invitation_for_a_closed_requirement_or_an_inactive_client(self):  # BUG-09
        closed = self.make_role(status="closed")
        r = self.invite(closed)
        self.assertEqual(r.status_code, 409)
        self.assertIn("closed", r.json()["detail"])
        self.assertEqual(self.invite().status_code, 200)  # the open one is fine
        self.c.put("/clients/%s" % self.client["id"], json={"name": "Acme", "email": "", "status": "inactive"})
        again = self.invite(candidate_email="other@example.com", candidate_name="Other Person")
        self.assertEqual(again.status_code, 409)
        self.assertIn("inactive", again.json()["detail"])

    def test_the_same_email_cannot_be_on_a_requirement_twice_by_name_and_email_either(self):  # BUG-10
        self.assertEqual(self.invite().status_code, 200)
        dup = self.invite(candidate_email="ASHA@example.com")  # capitals do not make a different person
        self.assertEqual(dup.status_code, 409)
        self.assertIn("already on this requirement", dup.json()["detail"])
        other = self.make_role()
        self.assertEqual(self.invite(other).status_code, 200)  # another requirement is fine

    def test_a_time_that_has_passed_is_refused_but_a_recent_one_is_not(self):  # BUG-11
        past = self.invite(link_mode="scheduled", slot_start=iso(-timedelta(hours=3)))
        self.assertEqual(past.status_code, 422)
        self.assertIn("already passed", past.json()["detail"])
        self.assertEqual(self.invite(link_mode="scheduled", slot_start=iso(-timedelta(minutes=5)), candidate_email="b@example.com", candidate_name="Bea Roy").status_code, 200)  # still inside its window
        self.assertEqual(self.invite(link_mode="scheduled", slot_start=iso(timedelta(days=1)), candidate_email="c@example.com", candidate_name="Cy Roy").status_code, 200)

    def test_invalid_email_addresses_are_refused(self):  # BUG-12
        for bad in ("abc", "a@b", "a b@c.com", "a@@c.com", "a@b..com", "@c.com", "a@c.", "a@c.x", "a,b@c.com"):
            r = self.invite(candidate_email=bad)
            self.assertEqual(r.status_code, 422, bad)
        for good in ("asha.rao+test@example.co.in", "a@b.io"):
            self.assertEqual(self.invite(candidate_email=good, candidate_name="Some One").status_code, 200, good)
        users = self.c.post("/admin/users", json={"email": "not an email", "name": "Bad Email", "role": "recruiter"})
        self.assertIn(users.status_code, (400, 422))

    def test_a_failed_invitation_leaves_no_candidate_behind(self):  # BUG-13
        failed = self.invite(link_mode="scheduled", slot_start=iso(timedelta(days=1)), expires_at=iso(timedelta(hours=1)),
                             candidate_email="ghost@example.com", candidate_name="Ghost Person")  # the link would end before it starts
        self.assertEqual(failed.status_code, 422)
        emails = [x["email"] for x in self.c.get("/candidates").json()["candidates"]]
        self.assertNotIn("ghost@example.com", emails)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class BlankTextTests(unittest.TestCase):
    def test_a_title_or_description_of_only_spaces_is_not_accepted(self):  # BUG-14
        c = make_client()
        self.addCleanup(cleanup, c)
        client = c.post("/clients", json={"name": "Acme", "email": "", "status": "active"}).json()
        base = {"job_description": JD, "title": "Backend", "skills": ["python"], "client_id": client["id"]}
        self.assertEqual(c.post("/roles", json={**base, "title": "     "}).status_code, 422)
        self.assertEqual(c.post("/roles", json={**base, "job_description": " " * 40}).status_code, 422)
        made = c.post("/roles", json={**base, "title": "  Backend   engineer  "})
        self.assertEqual(made.status_code, 200)
        self.assertEqual(c.get("/roles/%s" % made.json()["id"]).json()["title"], "Backend engineer")
        role_id = made.json()["id"]
        self.assertEqual(c.put("/roles/%s" % role_id, json={**base, "title": "   "}).status_code, 422)  # an edit cannot blank it either


if __name__ == "__main__":
    unittest.main()
