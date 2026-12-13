#!/usr/bin/env python3
"""End-to-end smoke test of a running Candidate screening server, over HTTP(S).

Use it after a deploy (staging first), or any time you want proof that the main paths work:

    SMOKE_PASSWORD='...' python scripts/smoke_test.py --base-url https://screen.example.com --email admin@example.com
    SMOKE_PASSWORD='...' SMOKE_TOTP_SECRET='BASE32SECRET' python scripts/smoke_test.py --base-url ... --email ...   (admin with two-step sign-in)

What it checks:
  1. The server is up and ready (database, code sandbox), and answers without a sign-in only where it should.
  2. A staff member can sign in, and the two-step code works when it is switched on.
  3. A client, a role and a candidate can be made, a 24-hour invitation created, and the candidate's link opened.
  4. The candidate's path: consent, setup, the knowledge round, and the integrity warnings (no counts shown to the candidate).
  5. The reviewer sees the session; deleting it works.
  6. Access control: an unsigned-in visitor and a recruiter are refused what they should not reach.

It writes test records (names start with "SMOKE") and removes the session at the end. Use --read-only on a live server to run only
checks 1, 2 and 6 (nothing is written except one temporary recruiter account, which is switched off again).

Needs only Python 3.9+ and httpx (already in backend/requirements.lock). Exit code 0 means every check passed.
"""
import argparse
import os
import sys
import time
import uuid

import httpx

GREEN, RED, DIM, END = "\033[32m", "\033[31m", "\033[2m", "\033[0m"
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("  %s %s%s" % ((GREEN + "PASS" + END) if ok else (RED + "FAIL" + END), name, (DIM + "  " + str(detail) + END) if detail and not ok else ""))
    return bool(ok)


class Session:
    """One browser's worth of cookies. Cookies are kept by hand so a Secure cookie also works over plain http on localhost."""

    def __init__(self, base, prefix="/api"):
        self.base = base.rstrip("/") + prefix
        self.http = httpx.Client(timeout=30, follow_redirects=False)
        self.cookies = {}

    def call(self, method, path, **kw):
        headers = {"X-Requested-With": "screenkit", **kw.pop("headers", {})}
        if self.cookies:
            headers["Cookie"] = "; ".join("%s=%s" % kv for kv in self.cookies.items())
        r = self.http.request(method, self.base + path, headers=headers, **kw)
        for raw in r.headers.get_list("set-cookie"):
            name, _, rest = raw.partition("=")
            value = rest.split(";", 1)[0]
            if value in ("", '""') or "max-age=0" in raw.lower():
                self.cookies.pop(name.strip(), None)
            else:
                self.cookies[name.strip()] = value
        return r

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, json=body if body is not None else {}, **kw)


_last_step = [0]


def fresh_totp(secret):
    """A code the server has not seen yet. The server accepts each code once, so wait for the next 30 second step if this one was used."""
    while int(time.time() // 30) <= _last_step[0]:
        time.sleep(1)
    _last_step[0] = int(time.time() // 30)
    return totp(secret)


def totp(secret):
    """The current six-digit code for a base32 secret (RFC 6238), so the script needs no extra package."""
    import base64
    import hashlib
    import hmac
    import struct
    key = base64.b32decode(secret.replace(" ", "").upper() + "=" * (-len(secret.replace(" ", "")) % 8))
    digest = hmac.new(key, struct.pack(">Q", int(time.time() // 30)), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return "%06d" % ((struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10 ** 6)


PREFIX = "/api"


def sign_in(base, email, password, totp_secret=None):
    s = Session(base, PREFIX)
    r = s.post("/auth/login", {"email": email, "password": password})
    if r.status_code == 200 or r.json().get("detail", {}).get("reason") != "mfa_required":
        return s, r
    r = s.post("/auth/login", {"email": email, "password": password, "otp": fresh_totp(totp_secret) if totp_secret else ""})
    if r.status_code != 200 and totp_secret:
        # The server takes each code once. If another run used this 30 second step a moment ago, wait for the next step and try once more.
        _last_step[0] = max(_last_step[0], int(time.time() // 30))
        r = s.post("/auth/login", {"email": email, "password": password, "otp": fresh_totp(totp_secret)})
    return s, r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True, help="the address people use, for example https://screen.example.com")
    ap.add_argument("--email", required=True, help="an admin account")
    ap.add_argument("--api-prefix", default="/api", help='where the API lives under the address. The web app serves it at /api. Use "" to test the backend directly')
    ap.add_argument("--read-only", action="store_true", help="skip the checks that write candidate test data (use on a live server)")
    ap.add_argument("--bootstrap", action="store_true", help="a brand new admin: set a new password and two-step sign-in first, and print the secret")
    args = ap.parse_args()
    global PREFIX
    PREFIX = args.api_prefix
    password = os.environ.get("SMOKE_PASSWORD", "")
    secret = os.environ.get("SMOKE_TOTP_SECRET", "") or None
    if not password:
        sys.exit("Set the admin password in the SMOKE_PASSWORD environment variable.")
    tag = "SMOKE " + uuid.uuid4().hex[:6]
    base = args.base_url

    print("\n1. The server")
    anon = Session(base, PREFIX)
    r = anon.get("/health")
    check("health answers", r.status_code == 200 and r.json().get("status") == "ok", r.text[:100])
    r = anon.get("/ready")
    ready = r.json() if r.status_code in (200, 503) else {}
    check("ready: the database answers", r.status_code == 200 and ready.get("status") == "ready", r.text[:150])
    check("ready: the code sandbox is up", ready.get("code_sandbox") == "ok", "code_sandbox = %s" % ready.get("code_sandbox"))
    for path in ("/roles", "/dashboard", "/candidates", "/clients", "/settings/defaults", "/admin/users", "/admin/audit"):
        check("anonymous is refused: GET %s" % path, anon.get(path).status_code == 401, anon.get(path).status_code)
    r = anon.post("/clients", {"name": "x"})
    check("anonymous cannot write: POST /clients", r.status_code in (401, 403), r.status_code)
    r = anon.http.post(anon.base + "/auth/login", json={"email": "a@b.co", "password": "x"})  # no X-Requested-With header
    check("a request without the anti-forgery header is refused", r.status_code in (400, 401, 403), r.status_code)
    check("wrong password gives the same plain answer as an unknown user",
          anon.post("/auth/login", {"email": args.email, "password": "wrong-" + uuid.uuid4().hex}).json() ==
          anon.post("/auth/login", {"email": "nobody-%s@example.test" % uuid.uuid4().hex[:6], "password": "wrong"}).json())
    r = anon.http.get(anon.base + "/roles", headers={"X-Requested-With": "screenkit"})
    check("answers carry safety headers (nosniff, no caching)", r.headers.get("x-content-type-options") == "nosniff" and "no-store" in r.headers.get("cache-control", ""), dict(r.headers))

    print("\n2. Staff sign-in")
    s, r = sign_in(base, args.email, password, secret)
    if args.bootstrap and r.status_code == 200 and r.json()["user"]["must_change_password"]:
        new_password = password + "-" + uuid.uuid4().hex[:8] + "Aa1!"
        pr = s.post("/auth/change-password", {"current": password, "new": new_password})
        check("first sign-in: the temporary password is changed", pr.status_code == 200, pr.text[:120])
        password = new_password
        print(DIM + "  new password: %s" % password + END)
    me = s.get("/auth/me")
    if me.status_code == 200 and me.json().get("mfa_setup_required"):
        if args.bootstrap:
            setup = s.post("/auth/mfa/setup").json()
            secret = setup["secret"]
            cr = s.post("/auth/mfa/confirm", {"code": fresh_totp(secret)})
            check("first sign-in: two-step sign-in is switched on", cr.status_code == 200, cr.text[:120])
            print(DIM + "  two-step secret: %s" % secret + END)
        else:
            check("the admin account has finished its first-time setup (use --bootstrap once)", False)
    me = s.get("/auth/me")
    check("signed in as an admin", me.status_code == 200 and me.json()["user"]["role"] == "admin", me.text[:120])
    if secret:
        s2, r2 = sign_in(base, args.email, password, secret)
        check("two-step: a correct code signs in", r2.status_code == 200 and s2.get("/auth/me").status_code == 200)
        bad = Session(base, PREFIX).post("/auth/login", {"email": args.email, "password": password, "otp": "000000"})
        check("two-step: a wrong code is refused", bad.status_code in (401, 403), bad.status_code)
        s2.post("/auth/logout")
        check("signing out ends the session", s2.get("/auth/me").status_code == 401)
    if me.status_code != 200:
        sys.exit("\nCannot go on without a signed-in admin.")

    session_id = None
    if not args.read_only:
        print("\n3. Records and the invitation")
        skill = "smoketest"
        bank = [
            {"id": "smoke-mcq-1", "type": "mcq", "skill": skill, "level": 2, "text": "SMOKE TEST: which of these is a fruit?", "options": "Carrot|Apple|Potato", "answer": "Apple"},
            {"id": "smoke-mcq-2", "type": "mcq", "skill": skill, "level": 2, "text": "SMOKE TEST: which of these is a colour?", "options": "Blue|Table|Chair", "answer": "Blue"},
            {"id": "smoke-th-1", "type": "theory", "skill": skill, "level": 2, "text": "SMOKE TEST: in a sentence, what is a test for?",
             "rubric": "No answer|Vague|Clear|Clear with an example"},
            {"id": "smoke-sc-1", "type": "scenario", "skill": skill, "level": 2, "text": "SMOKE TEST: a check fails on the server. What do you do first?",
             "rubric": "No answer|Guesses|Reads the log first|Reads the log and finds the cause"},
        ]
        imp = s.post("/question-bank/import", {"format": "json", "content": __import__("json").dumps(bank)})
        check("test questions can be imported", imp.status_code == 200 and not imp.json().get("errors"), imp.text[:200])
        ap = s.post("/question-bank/bulk-status", {"ids": [q["id"] for q in bank], "status": "approved"})
        check("an admin can approve questions", ap.status_code == 200, ap.text[:150])
        c = s.post("/clients", {"name": tag + " client", "email": ""})
        check("a client without an email can be added", c.status_code == 200, c.text[:150])
        client_id = c.json().get("id")
        role = s.post("/roles", {"title": tag + " role", "client_id": client_id, "skills": [skill],
                                 "job_description": "Smoke test role: build and run backend services in Python with SQL databases.", "level": 2,
                                 "overrides": {"mcq_count": 2, "theory_count": 1, "scenario_count": 1, "coding_task_count": 1, "coding_pick": 1,
                                               "coding_languages": ["javascript"]}})
        check("a role can be created", role.status_code == 200, role.text[:200])
        role_id = role.json().get("id")
        bad = s.post("/roles", {"title": "x" * 300, "client_id": client_id, "skills": ["python"], "job_description": "y" * 30})
        check("bad data gets a readable 422, not a crash", bad.status_code == 422 and isinstance(bad.json().get("detail"), list), bad.text[:150])
        cand = s.post("/candidates", {"first_name": "Smoke", "last_name": tag[-6:], "email": "smoke-%s@example.test" % tag[-6:].lower(), "phone": "+91 90000 12345",
                                      "skills": [skill]})
        check("a candidate can be added", cand.status_code == 200, cand.text[:150])
        dup = s.post("/candidates", {"first_name": "Again", "last_name": "Smoke", "email": cand.json().get("email", "").upper(), "phone": "+91 90000 12345"})
        check("the same email in capitals is refused (one record per email)", dup.status_code == 409, dup.status_code)
        inv = s.post("/roles/%s/invitations" % role_id, {"candidate_id": cand.json().get("id"), "link_mode": "open", "send_email": False})
        check("a 24-hour invitation is created", inv.status_code == 200 and inv.json().get("link"), inv.text[:200])
        again = s.post("/roles/%s/invitations" % role_id, {"candidate_id": cand.json().get("id"), "link_mode": "open", "send_email": False})
        check("a second invite to the same requirement is refused", again.status_code == 409, again.status_code)
        token = (inv.json().get("link") or "").rsplit("/", 1)[-1]

        print("\n4. The candidate's path")
        cand_s = Session(base, PREFIX)  # a candidate has no account: the link is the key
        red = cand_s.post("/candidate/redeem", {"token": token})
        check("the candidate's link opens", red.status_code == 200 and red.json().get("session_id"), red.text[:200])
        session_id = red.json().get("session_id")
        reopened = Session(base, PREFIX).post("/candidate/redeem", {"token": token})  # opened again before the test has started: the same session
        check("a link opened but not started can be opened again, with the same session",
              reopened.status_code == 200 and reopened.json().get("session_id") == session_id, reopened.status_code)
        check("the session tells the browser the time-away and look-away numbers", red.json().get("tab_away_seconds", 0) >= 1 and "looking_away_min_seconds" in red.json())
        base_s = "/sessions/%s" % session_id
        cons = cand_s.get(base_s + "/consent").json()
        check("the consent text is the confirmed wording", cons.get("final") is True and "AI interviewer" in cons.get("text", "") and "the test ends" in cons.get("text", ""))
        acc = cand_s.post(base_s + "/consent", {"version": cons["version"]})
        check("the candidate can agree", acc.status_code == 200, acc.text[:120])
        check("agreeing is saved with the exact words", acc.json()["accepted"]["text"] == cons["text"])
        st = cand_s.post(base_s + "/setup", {"camera": False, "face_detected": False, "lighting": "good", "mic": True})
        check("the setup result is recorded", st.status_code == 200, st.text[:150])
        mq = cand_s.post(base_s + "/mcq/start")
        check("the knowledge round starts", mq.status_code == 200, mq.text[:150])
        closed = Session(base, PREFIX).post("/candidate/redeem", {"token": token})
        check("once the test has started the link is closed", closed.status_code in (410, 409, 403), closed.status_code)
        state = cand_s.get(base_s + "/mcq").json()
        qs = state.get("questions", [])
        check("the knowledge round has questions", len(qs) > 0, str(state)[:150])
        for q in qs:
            if q["type"] == "mcq" and q.get("options"):
                cand_s.call("PUT", base_s + "/mcq/answer", json={"question_id": q["id"], "choices": [0]})
            elif q["type"] == "theory":
                cand_s.call("PUT", base_s + "/mcq/answer", json={"question_id": q["id"], "text": "A short typed answer for the smoke test."})
        sub = cand_s.post(base_s + "/mcq/submit")
        check("the knowledge round can be submitted", sub.status_code == 200, sub.text[:150])
        ev = cand_s.post(base_s + "/events", {"type": "tab_switch", "t": 5.0})
        check("a tab switch gets a warning with no counts and no 'session continues'",
              ev.status_code == 200 and ev.json().get("message") == "Warning: leaving the test window was detected.", ev.text[:200])
        check("the warning keeps the count on the server", ev.json().get("count") == 1)

        print("\n5. The reviewer's view")
        det = s.get("/sessions/%s/detail" % session_id)
        check("the reviewer sees the session", det.status_code == 200 and det.json().get("consent"), det.text[:150])
        check("the reviewer sees the integrity count and the limit", det.json()["integrity"]["counts"]["tab_switch"] == 1 and det.json()["integrity"]["limits"]["tab_switch"] >= 1)
        dash = s.get("/dashboard").json()
        check("the dashboard lists the candidate", any(r.get("session_id") == session_id for r in dash.get("candidates", [])))
        lst = s.get("/candidates").json()
        check("the candidates page lists the candidate", any(c["email"].startswith("smoke-") for c in lst["candidates"]))
        rm = s.call("DELETE", "/admin/sessions/%s" % session_id)
        check("an admin can delete a candidate's data", rm.status_code == 200, rm.text[:120])
        check("the deleted session is gone", s.get("/sessions/%s/detail" % session_id).status_code == 404)
        for q in bank:
            s.post("/question-bank/%s/status" % q["id"], {"status": "retired"})  # the test questions are taken out of use again

    print("\n6. Access control with a recruiter account")
    u = s.post("/admin/users", {"email": "smoke-recruiter-%s@example.test" % uuid.uuid4().hex[:6], "name": tag + " recruiter", "role": "recruiter"})
    check("an admin can create a recruiter", u.status_code == 200, u.text[:150])
    if u.status_code == 200:
        email, temp, uid = u.json()["user"]["email"], u.json()["temporary_password"], u.json()["user"]["id"]
        rs, rl = sign_in(base, email, temp)
        check("the recruiter signs in with the temporary password", rl.status_code == 200, rl.text[:120])
        new = temp + "Zz9!"
        check("the recruiter must set their own password", rs.post("/auth/change-password", {"current": temp, "new": new}).status_code == 200)
        check("a recruiter can read the dashboard", rs.get("/dashboard").status_code == 200)
        for method, path, body in (("GET", "/admin/users", None), ("GET", "/admin/audit", None), ("PUT", "/settings/defaults", {"looking_away_limit": 3}),
                                   ("POST", "/admin/users", {"email": "x@y.co", "name": "x", "role": "admin"})):
            r = rs.call(method, path, **({"json": body} if body is not None else {}))
            check("a recruiter is refused: %s %s" % (method, path), r.status_code == 403, r.status_code)
        s.call("PATCH", "/admin/users/%s" % uid, json={"active": False})
        check("a switched-off account can no longer sign in", sign_in(base, email, new)[1].status_code in (401, 403))

    print("\n7. Signing out")
    s.post("/auth/logout")
    check("after sign-out the admin screens are closed", s.get("/admin/users").status_code == 401)

    failed = [n for n, ok in results if not ok]
    print("\n%d checks, %d passed, %d failed" % (len(results), len(results) - len(failed), len(failed)))
    for n in failed:
        print("  " + RED + "FAILED: " + END + n)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
