"""Staff accounts end to end: sign-in, lockout, temporary passwords, roles, authenticator codes, expiry, the audit trail,
and that the demo sandbox stays open while production does not."""
import unittest

from helpers import HAVE_API, cleanup, make_client, JD

if HAVE_API:
    from app import auth
    from app.users import MAX_FAILED_ATTEMPTS, LOCKOUT_SECONDS

PW = "a long and unusual passphrase"
H = {"X-Requested-With": "screenkit"}  # what the web app adds to every request


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class AccountTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.now = [1_800_000_000.0]
        self.ctx.auth.clock = lambda: self.now[0]  # a clock the tests can move
        self.admin, _ = self.ctx.auth.create_user("ada@example.com", "Ada Admin", "admin", PW)

    def login(self, email="ada@example.com", password=PW, otp=None, client=None):
        body = {"email": email, "password": password}
        if otp:
            body["otp"] = otp
        return (client or self.c).post("/auth/login", json=body)

    def other_client(self):
        c = make_client(data_dir=self.c.data_dir, AUTH_DISABLED="false")
        self.addCleanup(cleanup, c)
        c.app.state.contexts["prod"].auth.clock = lambda: self.now[0]
        return c

    # ---- basics -----------------------------------------------------------------------------------
    def test_staff_routes_need_a_sign_in_but_candidate_routes_do_not(self):
        self.assertEqual(self.c.get("/dashboard").status_code, 401)
        self.assertEqual(self.c.get("/admin/users").status_code, 401)
        self.assertEqual(self.c.get("/health").status_code, 200)
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": "x"}).status_code, 404)  # reachable, just not valid
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.c.get("/dashboard").status_code, 200)

    def test_the_sign_in_cookie_is_locked_down(self):
        secure = make_client(AUTH_DISABLED="false", COOKIE_SECURE="true")
        self.addCleanup(cleanup, secure)
        secure.app.state.contexts["prod"].auth.create_user("a@example.com", "Ann Lee", "admin", PW)
        header = secure.post("/auth/login", json={"email": "a@example.com", "password": PW}).headers["set-cookie"].lower()
        for flag in ("httponly", "secure", "samesite=lax", "path=/"):
            self.assertIn(flag, header)
        self.assertNotIn("screenkit_session=" + PW, header)

    def test_changing_things_needs_the_request_header_that_blocks_cross_site_posts(self):
        self.login()
        role = {"job_description": JD, "title": "Backend", "skills": ["python"]}
        self.assertEqual(self.c.post("/roles", json=role).status_code, 403)  # no header: how a forged cross-site form looks
        self.assertEqual(self.c.post("/roles", json=role, headers=H).status_code, 200)

    def test_logout_ends_the_session_on_the_server(self):
        self.login()
        token = self.c.cookies.get("screenkit_session")
        self.assertEqual(self.c.post("/auth/logout", headers=H).status_code, 200)
        self.c.cookies.set("screenkit_session", token)  # an attacker who kept a copy of the cookie
        self.assertEqual(self.c.get("/dashboard").status_code, 401)

    def test_no_secrets_come_back_from_the_api(self):
        self.login()
        users = self.c.get("/admin/users").text
        me = self.c.get("/auth/me").text
        for text in (users, me):
            for secret in ("password_hash", "argon2", "totp_secret", PW):
                self.assertNotIn(secret, text)

    # ---- wrong passwords and lockout --------------------------------------------------------------
    def test_a_wrong_password_and_an_unknown_email_look_the_same(self):
        a = self.login(password="wrong password here")
        b = self.login(email="nobody@example.com")
        self.assertEqual((a.status_code, b.status_code), (401, 401))
        self.assertEqual(a.json(), b.json())

    def test_repeated_wrong_passwords_lock_the_account_for_a_while(self):
        for _ in range(MAX_FAILED_ATTEMPTS):
            self.assertEqual(self.login(password="wrong password here").status_code, 401)
        locked = self.login()  # the right password, but the account is locked
        self.assertEqual(locked.status_code, 401)
        self.assertEqual(locked.json()["detail"]["reason"], "invalid_credentials")  # locking is not revealed
        self.now[0] += LOCKOUT_SECONDS + 1
        self.assertEqual(self.login().status_code, 200)

    def test_a_successful_sign_in_resets_the_failure_count(self):
        for _ in range(MAX_FAILED_ATTEMPTS - 1):
            self.login(password="wrong password here")
        self.assertEqual(self.login().status_code, 200)
        for _ in range(MAX_FAILED_ATTEMPTS - 1):
            self.login(password="wrong password here")
        self.assertEqual(self.login().status_code, 200)  # still not locked

    def test_failed_and_successful_sign_ins_are_in_the_audit_log(self):
        self.login(password="wrong password here")
        self.login()
        actions = [e["action"] for e in self.ctx.store.audit_entries()]
        self.assertIn("auth.login_failed", actions)
        self.assertIn("auth.login", actions)

    # ---- sessions expire ---------------------------------------------------------------------------
    def test_a_sign_in_ends_after_the_idle_time_and_after_the_maximum_time(self):
        self.login()
        self.now[0] += 60 * 60  # an hour of silence is within the 2 hour idle limit
        self.assertEqual(self.c.get("/dashboard").status_code, 200)
        self.now[0] += 3 * 60 * 60  # three hours of silence is not
        self.assertEqual(self.c.get("/dashboard").status_code, 401)
        self.login()
        for _ in range(7):  # active every hour: the 12 hour maximum still ends it
            self.now[0] += 60 * 60
            self.c.get("/dashboard")
        self.now[0] += 6 * 60 * 60
        self.assertEqual(self.c.get("/dashboard").status_code, 401)

    # ---- admin creates people; temporary passwords ---------------------------------------------------
    def test_new_staff_get_a_temporary_password_and_must_choose_their_own(self):
        self.login()
        made = self.c.post("/admin/users", json={"email": "Meera@Example.com", "name": "Meera Nair", "role": "recruiter"}, headers=H).json()
        temp = made["temporary_password"]
        self.assertEqual(made["user"]["email"], "meera@example.com")
        self.assertTrue(made["user"]["must_change_password"])
        self.assertNotIn("temporary_password", self.c.get("/admin/users").text)  # shown once only

        meera = self.other_client()
        self.assertEqual(self.login("meera@example.com", temp, client=meera).status_code, 200)
        blocked = meera.get("/dashboard")
        self.assertEqual((blocked.status_code, blocked.json()["detail"]["reason"]), (403, "password_change_required"))
        self.assertEqual(meera.get("/auth/me").status_code, 200)  # she can still see who she is, to be sent to the change page
        weak = meera.post("/auth/change-password", json={"current": temp, "new": "password123"}, headers=H)
        self.assertEqual(weak.status_code, 422)
        self.assertEqual(meera.post("/auth/change-password", json={"current": "not it", "new": "a brand new passphrase!"}, headers=H).status_code, 400)
        self.assertEqual(meera.post("/auth/change-password", json={"current": temp, "new": "a brand new passphrase!"}, headers=H).status_code, 200)
        self.assertEqual(meera.get("/dashboard").status_code, 200)
        self.assertEqual(self.login("meera@example.com", temp, client=self.other_client()).status_code, 401)  # the temporary one is dead

    def test_changing_a_password_signs_out_the_other_devices(self):
        phone = self.other_client()
        self.login(client=phone)
        self.login()
        self.assertEqual(phone.get("/dashboard").status_code, 200)
        r = self.c.post("/auth/change-password", json={"current": PW, "new": "another long passphrase here"}, headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.c.get("/dashboard").status_code, 200)  # this device stays signed in
        self.assertEqual(phone.get("/dashboard").status_code, 401)  # the other one does not

    def test_admin_can_reset_a_forgotten_password(self):
        self.login()
        uid = self.c.post("/admin/users", json={"email": "m@example.com", "name": "Meera Nair", "role": "recruiter"}, headers=H).json()["user"]["id"]
        reset = self.c.post("/admin/users/%s/reset-password" % uid, headers=H).json()
        self.assertEqual(self.login("m@example.com", reset["temporary_password"], client=self.other_client()).status_code, 200)

    def test_duplicate_email_and_bad_input_are_refused(self):
        self.login()
        dup = self.c.post("/admin/users", json={"email": "ADA@example.com", "name": "x", "role": "admin"}, headers=H)
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(self.c.post("/admin/users", json={"email": "no-at-sign", "name": "x", "role": "admin"}, headers=H).status_code, 422)
        self.assertEqual(self.c.post("/admin/users", json={"email": "x@example.com", "name": "x", "role": "boss"}, headers=H).status_code, 422)

    # ---- roles ---------------------------------------------------------------------------------------
    def make_user(self, email, role):
        user, _ = self.ctx.auth.create_user(email, "Test " + role.title(), role, PW)
        client = self.other_client()
        self.assertEqual(self.login(email, client=client).status_code, 200)
        return user, client

    def test_roles_limit_what_each_person_can_reach(self):
        _, recruiter = self.make_user("rec@example.com", "recruiter")
        _, sme = self.make_user("sme@example.com", "sme")
        self.assertEqual(recruiter.get("/dashboard").status_code, 200)
        self.assertEqual(recruiter.get("/admin/users").status_code, 403)
        self.assertEqual(recruiter.get("/admin/audit").status_code, 403)
        self.assertEqual(recruiter.post("/admin/users", json={"email": "z@example.com", "name": "Z", "role": "admin"}, headers=H).status_code, 403)
        self.assertEqual(sme.get("/dashboard").status_code, 403)  # SMEs see no candidate data
        self.assertEqual(sme.get("/auth/me").status_code, 200)
        self.login()
        self.assertEqual(self.c.get("/admin/users").status_code, 200)
        self.assertEqual(self.c.get("/admin/audit").status_code, 200)

    def test_disabling_someone_signs_them_out_at_once(self):
        user, recruiter = self.make_user("rec@example.com", "recruiter")
        self.login()
        self.assertEqual(self.c.patch("/admin/users/%s" % user.id, json={"active": False}, headers=H).status_code, 200)
        self.assertEqual(recruiter.get("/dashboard").status_code, 401)
        self.assertEqual(self.login("rec@example.com", client=self.other_client()).status_code, 401)
        self.c.patch("/admin/users/%s" % user.id, json={"active": True}, headers=H)
        self.assertEqual(self.login("rec@example.com", client=self.other_client()).status_code, 200)

    def test_there_is_always_one_active_admin_and_you_cannot_lock_yourself_out(self):
        self.login()
        self.assertEqual(self.c.patch("/admin/users/%s" % self.admin.id, json={"active": False}, headers=H).status_code, 409)
        self.assertEqual(self.c.patch("/admin/users/%s" % self.admin.id, json={"role": "recruiter"}, headers=H).status_code, 409)
        second, _ = self.make_user("two@example.com", "admin")
        self.assertEqual(self.c.patch("/admin/users/%s" % second.id, json={"role": "recruiter"}, headers=H).status_code, 200)

    def test_staff_actions_are_recorded_under_the_persons_email(self):
        _, recruiter = self.make_user("rec@example.com", "recruiter")
        recruiter.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"]}, headers=H)
        entry = next(e for e in self.ctx.store.audit_entries() if e["action"] == "role.create")
        self.assertEqual(entry["actor"], "rec@example.com")

    # ---- authenticator codes -------------------------------------------------------------------------
    def enroll_mfa(self, client=None):
        client = client or self.c
        secret = client.post("/auth/mfa/setup", headers=H).json()["secret"]
        code = auth.totp_code(secret, self.now[0])
        self.assertEqual(client.post("/auth/mfa/confirm", json={"code": code}, headers=H).status_code, 200)
        return secret

    def test_authenticator_codes_are_asked_for_once_switched_on(self):
        self.login()
        secret = self.enroll_mfa()
        fresh = self.other_client()
        self.assertEqual(self.login(client=fresh).json()["detail"]["reason"], "mfa_required")
        self.assertEqual(self.login(otp="000000", client=fresh).status_code, 401)
        self.now[0] += 30  # next code: the one used to switch it on cannot be reused
        self.assertEqual(self.login(otp=auth.totp_code(secret, self.now[0]), client=fresh).status_code, 200)
        self.assertEqual(fresh.get("/dashboard").status_code, 200)

    def test_an_authenticator_code_works_only_once(self):
        self.login()
        secret = self.enroll_mfa()
        self.now[0] += 30
        code = auth.totp_code(secret, self.now[0])
        self.assertEqual(self.login(otp=code, client=self.other_client()).status_code, 200)
        self.assertEqual(self.login(otp=code, client=self.other_client()).status_code, 401)  # replay

    def test_a_wrong_code_during_setup_does_not_switch_it_on(self):
        self.login()
        self.c.post("/auth/mfa/setup", headers=H)
        self.assertEqual(self.c.post("/auth/mfa/confirm", json={"code": "123456"}, headers=H).status_code, 400)
        self.assertFalse(self.c.get("/auth/me").json()["user"]["mfa_enabled"])

    def test_authenticator_secrets_are_encrypted_in_the_database(self):
        self.login()
        secret = self.enroll_mfa()
        from app.db import UserRow
        from sqlalchemy import select
        with self.ctx.store.sessionmaker() as db:
            stored = db.scalar(select(UserRow.totp_secret_enc).where(UserRow.email == "ada@example.com"))
        self.assertNotIn(secret, stored)

    def test_turning_it_off_needs_the_password_and_an_admin_can_reset_a_lost_device(self):
        self.login()
        self.enroll_mfa()
        self.assertEqual(self.c.post("/auth/mfa/disable", json={"password": "wrong password here"}, headers=H).status_code, 400)
        self.assertEqual(self.c.post("/auth/mfa/disable", json={"password": PW}, headers=H).status_code, 200)
        self.assertEqual(self.login(client=self.other_client()).status_code, 200)
        self.enroll_mfa()
        user, _ = self.make_user("rec@example.com", "recruiter")
        rec_client = self.other_client()
        self.login("rec@example.com", client=rec_client)
        self.enroll_mfa(rec_client)
        self.assertEqual(self.c.post("/admin/users/%s/reset-mfa" % user.id, headers=H).status_code, 200)
        self.assertEqual(self.login("rec@example.com", client=self.other_client()).status_code, 200)  # no code needed now

    def test_the_mfa_policy_can_require_it_for_admins(self):
        strict = make_client(AUTH_DISABLED="false", MFA_POLICY="admins")
        self.addCleanup(cleanup, strict)
        ctx = strict.app.state.contexts["prod"]
        ctx.auth.create_user("boss@example.com", "Bo Boss", "admin", PW)
        ctx.auth.create_user("rec@example.com", "Rex Rec", "recruiter", PW)
        self.login("boss@example.com", client=strict)
        blocked = strict.get("/dashboard")
        self.assertEqual((blocked.status_code, blocked.json()["detail"]["reason"]), (403, "mfa_setup_required"))
        self.assertTrue(strict.get("/auth/me").json()["mfa_setup_required"])
        self.assertEqual(strict.post("/auth/mfa/disable", json={"password": PW}, headers=H).status_code, 409)
        secret = strict.post("/auth/mfa/setup", headers=H).json()["secret"]
        strict.post("/auth/mfa/confirm", json={"code": auth.totp_code(secret)}, headers=H)
        self.assertEqual(strict.get("/dashboard").status_code, 200)
        other = make_client(data_dir=strict.data_dir, AUTH_DISABLED="false", MFA_POLICY="admins")
        self.addCleanup(cleanup, other)
        self.login("rec@example.com", client=other)
        self.assertEqual(other.get("/dashboard").status_code, 200)  # recruiters are not affected

    # ---- the demo stays open, production does not -----------------------------------------------------
    def test_the_demo_sandbox_needs_no_sign_in_and_has_no_accounts(self):
        self.assertEqual(self.c.get("/demo/dashboard").status_code, 200)
        self.assertEqual(self.c.post("/demo/sandbox/seed").status_code, 200)
        me = self.c.get("/demo/auth/me").json()
        self.assertTrue(me["demo"])
        self.assertEqual(self.c.post("/demo/auth/login", json={"email": "ada@example.com", "password": PW}).status_code, 404)
        self.assertEqual(self.c.get("/demo/admin/users").status_code, 404)
        self.assertEqual(self.c.get("/dashboard").status_code, 401)  # production is still locked

    def test_the_demo_sandbox_cannot_be_used_to_reach_production_data(self):
        self.login()
        self.c.post("/roles", json={"job_description": JD, "title": "Real role", "skills": ["python"]}, headers=H)
        self.c.cookies.clear()
        self.assertEqual(self.c.get("/demo/dashboard").json()["stats"]["roles"], 0)  # the sandbox has none of it


if __name__ == "__main__":
    unittest.main()
