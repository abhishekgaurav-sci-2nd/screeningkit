"""API tests. Skipped automatically when fastapi/httpx are not installed (use backend/.venv)."""
import os
import unittest
from datetime import datetime, timezone

from helpers import HAVE_API, JD, agree, cleanup, make_client


NO_KNOWLEDGE_ROUND = {"mcq_count": 0, "theory_count": 0}  # tests of the spoken and coding rounds skip the knowledge round


def new_session(c, overrides=None, skills=("python", "sql"), agreed=True):
    role = c.post("/roles", json={"job_description": JD, "title": "Backend engineer", "skills": list(skills),
                                  "overrides": overrides or {}}).json()
    now = datetime.now(timezone.utc).isoformat()
    inv = c.post("/roles/%s/invitations" % role["id"],
                 json={"candidate_name": "Rahul", "candidate_email": "r@example.com", "slot_start": now}).json()
    token = inv["link"].rsplit("/", 1)[1]
    session = c.post("/candidate/redeem", json={"token": token}).json()
    if agreed:
        agree(c, session["session_id"])
    return role, inv, token, session


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ApiFlow(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def test_invite_redeem_once_and_integrity_end(self):
        role, inv, token, session = new_session(self.c, {"tab_switch_limit": 2})
        self.assertIn("BEGIN:VCALENDAR", inv["ics"])
        self.assertEqual(role["coverage_gaps"], [])
        sid = session["session_id"]
        again = self.c.post("/candidate/redeem", json={"token": token})  # not started yet: the same session carries on
        self.assertEqual((again.status_code, again.json()["session_id"]), (200, sid))
        self.c.post("/sessions/%s/mcq/start" % sid)  # the knowledge round, when this role has one
        self.c.post("/sessions/%s/interview/start" % sid)
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": token}).status_code, 410)  # started: closed
        first = self.c.post("/sessions/%s/events" % sid, json={"type": "tab_switch", "t": 5}).json()
        self.assertFalse(first["ended"])
        second = self.c.post("/sessions/%s/events" % sid, json={"type": "tab_switch", "t": 9}).json()
        self.assertTrue(second["ended"])
        self.assertEqual(self.c.post("/sessions/%s/interview/window" % sid).status_code, 409)

    def test_coverage_gap_warning_does_not_block(self):
        role, _, _, session = new_session(self.c, skills=("rust",))
        self.assertEqual(role["coverage_gaps"], ["rust"])
        self.assertTrue(session["session_id"])

    def test_spoken_interview_flow_with_audio_and_silence(self):
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        sid = session["session_id"]
        base = "/sessions/%s/interview" % sid
        st = self.c.post(base + "/start").json()
        self.assertEqual((st["phase"], st["question_number"], st["total_questions"]), ("asking", 1, 3))

        # cannot answer before the window is opened
        self.assertEqual(self.c.post(base + "/answer", json={"transcript": "hi"}).status_code, 409)

        st = self.c.post(base + "/window").json()
        self.assertEqual(st["phase"], "answering")
        self.assertTrue(st["window"]["accepts_audio"])
        self.assertEqual(self.c.post(base + "/window").status_code, 409)  # only one window per turn

        payload = b"\x1aE\xdf\xa3fake-webm"
        audio = self.c.put(base + "/audio/0", content=payload)
        self.assertEqual(audio.json()["bytes"], len(payload))
        self.assertEqual(self.c.put(base + "/audio/99", content=b"x").status_code, 404)

        st = self.c.post(base + "/answer", json={"transcript": "I would restart it", "source": "typed"}).json()
        self.assertEqual((st["phase"], st["question_number"]), ("asking", 2))

        self.c.post(base + "/window")
        st = self.c.post(base + "/answer", json={"transcript": ""}).json()  # silence
        self.assertEqual((st["phase"], st["question_number"]), ("asking", 3))
        self.c.post(base + "/window")
        st = self.c.post(base + "/answer", json={"transcript": "a last answer", "source": "typed"}).json()
        self.assertEqual(st["phase"], "done")

        turns = self.c.get(base + "/transcript").json()
        self.assertEqual(len(turns), 3)
        self.assertTrue(turns[1]["no_response"])  # the second question was answered with silence

    def finish_interview(self, sid):
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        while True:
            st = self.c.post(base + "/window").json()
            st = self.c.post(base + "/answer", json={"transcript": "a thorough answer because it matters, " * 3, "source": "typed"}).json()
            if st["phase"] == "done":
                return

    def test_coding_round_runs_visible_then_grades_hidden_and_logs_paste(self):
        from app.core.runner import NodeRunner
        if not NodeRunner().available():
            self.skipTest("Node 22+ not available")
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        sid = session["session_id"]
        base = "/sessions/%s/coding" % sid

        self.assertEqual(self.c.post(base + "/start").status_code, 409)  # spoken questions come first
        self.finish_interview(sid)

        st = self.c.post(base + "/start").json()
        self.assertGreater(st["window"]["remaining"], 1700)
        self.assertNotIn("hidden_tests", str(st))  # hidden tests never leave the server
        solutions = {
            "two-sum": "function twoSum(n,t){const m=new Map();for(let i=0;i<n.length;i++){if(m.has(t-n[i]))return [m.get(t-n[i]),i];m.set(n[i],i);}}",
            "balanced-brackets": "function isBalanced(s){const p={')':'(',']':'[','}':'{'};const st=[];for(const c of s){if('([{'.includes(c))st.push(c);else if(p[c]&&st.pop()!==p[c])return false;}return st.length===0;}",
        }
        task = next(t for t in st["tasks"] if t["id"] in solutions)
        tid, good = task["id"], solutions[task["id"]]

        r = self.c.post(base + "/run", json={"task_id": tid, "code": task["saved_code"]}).json()
        self.assertFalse(any(x["passed"] for x in r["results"]))  # starter code fails
        self.assertEqual(self.c.post(base + "/run", json={"task_id": tid, "code": good}).status_code, 429)  # rate limited

        self.assertEqual(self.c.put(base + "/code", json={"task_id": tid, "code": good}).status_code, 200)
        log = self.c.post(base + "/input", json={"task_id": tid, "events": [{"t": 3, "kind": "type", "chars": 1},
                                                                           {"t": 9, "kind": "paste", "chars": 220}]})
        self.assertEqual(log.json()["logged"], 2)
        self.assertEqual(self.c.put(base + "/final", json={"task_ids": [tid]}).status_code, 200)

        done = self.c.post(base + "/submit", json={"task_ids": [tid]}).json()
        self.assertTrue(done["submitted"])
        graded = next(t for t in done["tasks"] if t["id"] == tid)
        self.assertEqual(graded["submission"]["visible_passed"], graded["submission"]["visible_total"])
        self.assertNotIn("hidden", str(graded["submission"]))

        report = self.c.get(base + "/report").json()
        mine = next(t for t in report["tasks"] if t["task"] == tid)
        self.assertEqual(mine["typing"]["paste_count"], 1)
        self.assertEqual(self.c.post(base + "/submit", json={"task_ids": [tid]}).status_code, 200)  # idempotent
        self.assertEqual(self.c.put(base + "/code", json={"task_id": tid, "code": "late"}).status_code, 409)


if __name__ == "__main__":
    unittest.main()
