#!/usr/bin/env python3
"""Load test: many candidates taking the test at the same time, with reviewers watching the dashboard.

    SMOKE_PASSWORD='...' [SMOKE_TOTP_SECRET='...'] python scripts/load_test.py --base-url https://staging.example.com --email admin@example.com --candidates 50

Each simulated candidate follows the real path over HTTP: open the link, agree, setup, the knowledge round (answers and submit),
integrity events (leaving the window, pasting), the scenario round (typed answers, since no microphone is simulated), and the coding
round (save, run the example tests in the code sandbox, hand in, which runs the hidden tests). Meanwhile a few "reviewers" reload the
dashboard and the candidates page every few seconds, as the real dashboard does.

It reports, for every step, how many calls were made, how many failed, and the median, 95th percentile and slowest time. A failed step
or a slow 95th percentile (over --limit seconds) is a failure and the exit code is 1.

What it does NOT cover: the AI service (voice, live captions, photo checks, scoring), which needs its own capacity test, and the
browser itself. It needs approved test questions: it imports and approves a few named LOAD, and removes everything at the end.
"""
import argparse
import json
import os
import statistics
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test as base_tools  # noqa: E402  (the same Session and sign-in helpers)

lock = threading.Lock()
timings = {}   # step -> list of seconds
failures = {}  # step -> list of "status text"


def timed(step, fn):
    started = time.time()
    try:
        r = fn()
        ok = 200 <= r.status_code < 300
        detail = "%s %s" % (r.status_code, r.text[:140])
    except Exception as exc:  # a dropped connection or a timeout counts as a failure
        r, ok, detail = None, False, "%s: %s" % (type(exc).__name__, str(exc)[:120])
    took = time.time() - started
    with lock:
        timings.setdefault(step, []).append(took)
        if not ok:
            failures.setdefault(step, []).append(detail)
    return r if ok else None


def candidate(base, token, verbose):
    s = base_tools.Session(base, base_tools.PREFIX)
    red = timed("open the link", lambda: s.post("/candidate/redeem", {"token": token}))
    if red is None:
        return False
    sid = red.json()["session_id"]
    b = "/sessions/%s" % sid
    cons = timed("consent: read", lambda: s.get(b + "/consent"))
    if cons:
        timed("consent: agree", lambda: s.post(b + "/consent", {"version": cons.json()["version"]}))
    timed("setup result", lambda: s.post(b + "/setup", {"camera": False, "face_detected": False, "mic": True, "lighting": "good"}))
    timed("knowledge: start", lambda: s.post(b + "/mcq/start"))
    st = timed("knowledge: read", lambda: s.get(b + "/mcq"))
    for q in (st.json().get("questions", []) if st else []):
        if q["type"] == "theory":
            timed("knowledge: answer", lambda q=q: s.call("PUT", b + "/mcq/answer", json={"question_id": q["id"], "text": "A short typed answer written by the load test."}))
        else:
            timed("knowledge: answer", lambda q=q: s.call("PUT", b + "/mcq/answer", json={"question_id": q["id"], "choices": [0]}))
    timed("knowledge: submit", lambda: s.post(b + "/mcq/submit"))
    for i, kind in enumerate(("tab_switch", "paste", "tab_switch")):
        timed("integrity event", lambda kind=kind, i=i: s.post(b + "/events", {"type": kind, "t": 5.0 + i}))
    state = timed("scenario: start", lambda: s.post(b + "/interview/start"))
    guard = 0
    while state is not None and guard < 8:
        guard += 1
        phase = state.json().get("phase")
        if phase in ("done", "complete", "finished"):
            break
        w = timed("scenario: open the answer window", lambda: s.post(b + "/interview/window"))
        if w is None:
            break
        state = timed("scenario: submit a typed answer", lambda: s.post(b + "/interview/answer", {"transcript": "I would check the logs, find the cause, and fix it carefully.", "source": "typed"}))
        if state is not None and verbose:
            print("   phase after answer:", state.json().get("phase"))
    cs = timed("coding: start", lambda: s.post(b + "/coding/start"))
    if cs is not None:
        tasks = cs.json().get("tasks", [])
        if tasks:
            task = tasks[0]
            code = "function solve() { return 0; }\n"
            timed("typing events", lambda: s.post(b + "/coding/input", {"events": [{"t": 1.0, "kind": "type", "chars": 1}], "task_id": task["id"]}))
            timed("coding: save code", lambda: s.call("PUT", b + "/coding/code", json={"code": code, "task_id": task["id"]}))
            timed("coding: run the example tests", lambda: s.post(b + "/coding/run", {"code": code, "task_id": task["id"]}))
            timed("coding: mark final", lambda: s.call("PUT", b + "/coding/final", json={"task_ids": [task["id"]]}))
            timed("coding: hand in (hidden tests)", lambda: s.post(b + "/coding/submit", {"task_ids": [task["id"]]}))
    return True


def reviewer(admin, stop):
    while not stop.is_set():
        timed("reviewer: dashboard", lambda: admin.get("/dashboard"))
        timed("reviewer: candidates page", lambda: admin.get("/candidates"))
        stop.wait(5)


def pct(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--email", required=True)
    ap.add_argument("--api-prefix", default="/api")
    ap.add_argument("--candidates", type=int, default=50)
    ap.add_argument("--reviewers", type=int, default=5)
    ap.add_argument("--limit", type=float, default=2.0, help="the slowest acceptable 95th percentile for an ordinary step, in seconds (coding runs get five times as long)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    base_tools.PREFIX = args.api_prefix
    password, secret = os.environ.get("SMOKE_PASSWORD", ""), os.environ.get("SMOKE_TOTP_SECRET") or None
    if not password:
        sys.exit("Set the admin password in the SMOKE_PASSWORD environment variable.")
    admin, r = base_tools.sign_in(args.base_url, args.email, password, secret)
    if r.status_code != 200:
        sys.exit("Could not sign in: %s" % r.text[:200])

    tag = "LOAD " + uuid.uuid4().hex[:5]
    skill = "loadtest"
    bank = ([{"id": "load-mcq-%d" % i, "type": "mcq", "skill": skill, "level": 2, "text": "LOAD TEST question %d: pick the first option." % i,
              "options": "First|Second|Third", "answer": "First"} for i in range(1, 5)] +
            [{"id": "load-th-%d" % i, "type": "theory", "skill": skill, "level": 2, "text": "LOAD TEST theory question %d: write a short answer." % i,
              "rubric": "None|Vague|Clear|Clear with an example"} for i in range(1, 4)] +
            [{"id": "load-sc-%d" % i, "type": "scenario", "skill": skill, "level": 2, "text": "LOAD TEST scenario %d: what do you do when a check fails?" % i,
              "rubric": "None|Guess|Log first|Log then cause"} for i in range(1, 4)])
    admin.post("/question-bank/import", {"format": "json", "content": json.dumps(bank)})
    admin.post("/question-bank/bulk-status", {"ids": [q["id"] for q in bank], "status": "approved"})
    client = admin.post("/clients", {"name": tag + " client"}).json()
    role = admin.post("/roles", {"title": tag + " role", "client_id": client["id"], "skills": [skill], "level": 2,
                                 "job_description": "Load test role: nothing here is real, the candidates are made up by a script.",
                                 "overrides": {"mcq_count": 2, "theory_count": 1, "scenario_count": 2, "coding_task_count": 1, "coding_pick": 1, "coding_languages": ["javascript"]}}).json()
    tokens, session_ids = [], []
    print("Preparing %d candidates and invitations..." % args.candidates)
    for i in range(args.candidates):
        c = admin.post("/candidates", {"first_name": "Load", "last_name": "C%03d" % i, "email": "load-%s-%03d@example.test" % (tag[-5:].lower(), i), "phone": "+91 90000 %05d" % i}).json()
        inv = admin.post("/roles/%s/invitations" % role["id"], {"candidate_id": c["id"], "link_mode": "open", "send_email": False}).json()
        tokens.append(inv["link"].rsplit("/", 1)[-1])

    stop = threading.Event()
    reviewers = []
    for _ in range(args.reviewers):
        a = base_tools.Session(args.base_url, base_tools.PREFIX)
        a.cookies = dict(admin.cookies)  # the reviewers share the admin's sign-in, so the two-step code is used only once
        reviewers.append(threading.Thread(target=reviewer, args=(a, stop), daemon=True))
    for t in reviewers:
        t.start()
    print("Starting %d candidates at once and %d reviewers..." % (args.candidates, args.reviewers))
    started = time.time()
    barrier = threading.Barrier(args.candidates)

    def run(tok):
        barrier.wait()
        return candidate(args.base_url, tok, args.verbose)

    with ThreadPoolExecutor(max_workers=args.candidates) as pool:
        done = list(pool.map(run, tokens))
    wall = time.time() - started
    stop.set()
    for t in reviewers:
        t.join(timeout=10)

    print("\n%d candidates finished their path in %.1f s (%d got through the first step)\n" % (sum(1 for d in done if d), wall, sum(1 for d in done if d)))
    print("%-38s %6s %6s %8s %8s %8s" % ("step", "calls", "failed", "median", "p95", "slowest"))
    bad_slow, bad_failed = [], []
    for step in sorted(timings, key=lambda k: -len(timings[k])):
        v = timings[step]
        f = len(failures.get(step, []))
        limit = args.limit * (5 if step.startswith("coding: run") or step.startswith("coding: hand") else 1)
        flag = "" if f == 0 and pct(v, 95) <= limit else "  <-- " + ("FAILED" if f else "SLOW")
        print("%-38s %6d %6d %7.0fms %7.0fms %7.0fms%s" % (step, len(v), f, statistics.median(v) * 1000, pct(v, 95) * 1000, max(v) * 1000, flag))
        if f:
            bad_failed.append(step)
        elif pct(v, 95) > limit:
            bad_slow.append(step)
    for step, details in failures.items():
        print("\nFailures in '%s' (%d). First few:" % (step, len(details)))
        for d in sorted(set(details))[:3]:
            print("   " + d)

    # clean up: the sessions, then the test questions (a failure here is only reported: the results above are what matter)
    admin.http.timeout = 180
    try:
        dash = admin.get("/dashboard").json()
        for row in dash.get("candidates", []):
            if row.get("role_title", "").startswith(tag) and row.get("session_id"):
                admin.call("DELETE", "/admin/sessions/%s" % row["session_id"])
        for q in bank:
            admin.post("/question-bank/%s/status" % q["id"], {"status": "retired"})
    except Exception as exc:
        print("Clean-up did not finish (%s). Delete the sessions of '%s' by hand." % (type(exc).__name__, tag))

    print()
    if bad_failed or bad_slow:
        print("LOAD TEST FAILED. Failing steps: %s. Slow steps: %s." % (", ".join(bad_failed) or "none", ", ".join(bad_slow) or "none"))
        sys.exit(1)
    print("LOAD TEST PASSED: no failed calls, and every step's 95th percentile is within its limit.")


if __name__ == "__main__":
    main()
