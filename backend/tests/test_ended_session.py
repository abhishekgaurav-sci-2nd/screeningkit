"""A session that was ended (too many tab switches) takes nothing more. A tester found the server still accepted answers, uploads and
code after the end: the page stopped, but the server did not. A reviewer can reinstate a session, and then it works again."""
import unittest

from helpers import HAVE_API, cleanup, make_client
from test_api import NO_KNOWLEDGE_ROUND, new_session

H = {"X-Requested-With": "screenkit"}
LIMIT = {"tab_switch_limit": 2}


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class EndedSessionTakesNothingMoreTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def end(self, sid):
        for t in range(1, 40):  # tab switches until the limit ends the session
            if self.c.post("/sessions/%s/events" % sid, json={"type": "tab_switch", "t": t}).json()["ended"]:
                return
        self.fail("the session never ended")

    def refused(self, response, what):
        self.assertEqual(response.status_code, 409, "%s: %s" % (what, response.text))
        self.assertEqual(response.json()["detail"]["reason"], "session_ended", what)

    def reinstate(self, sid):
        r = self.c.post("/sessions/%s/integrity/reinstate" % sid, json={"reviewer": "Meera", "note": "a power cut, not cheating"})
        self.assertEqual(r.status_code, 200, r.text)

    # ---- knowledge round -------------------------------------------------------------------
    def test_knowledge_round_answers_and_submit_are_refused_after_the_end_and_work_after_reinstating(self):
        _, _, _, ses = new_session(self.c, LIMIT)
        sid = ses["session_id"]
        self.c.post("/sessions/%s/mcq/start" % sid)
        q = next(x for x in self.c.get("/sessions/%s/mcq" % sid).json()["questions"] if x.get("options"))
        self.end(sid)
        self.refused(self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": q["id"], "choices": [0]}, headers=H), "answer")
        self.refused(self.c.post("/sessions/%s/mcq/submit" % sid, headers=H), "submit")
        mcq = self.c.get("/sessions/%s/mcq" % sid).json()
        self.assertFalse(mcq["submitted"])  # nothing was saved or handed in
        self.reinstate(sid)
        self.assertEqual(self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": q["id"], "choices": [0]}, headers=H).status_code, 200)

    # ---- spoken round ----------------------------------------------------------------------
    def test_spoken_answers_audio_and_next_question_are_refused_after_the_end(self):
        _, _, _, ses = new_session(self.c, dict(NO_KNOWLEDGE_ROUND, **LIMIT))
        sid = ses["session_id"]
        self.c.post("/sessions/%s/interview/start" % sid)
        self.c.post("/sessions/%s/interview/window" % sid)
        self.end(sid)
        self.refused(self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "after the end", "source": "typed"}, headers=H), "answer")
        self.refused(self.c.put("/sessions/%s/interview/audio/0" % sid, content=b"audio", headers=H), "audio")
        self.refused(self.c.post("/sessions/%s/interview/next" % sid, headers=H), "next question")
        self.refused(self.c.post("/sessions/%s/interview/window" % sid, headers=H), "open a window")
        turn = self.c.get("/sessions/%s/detail" % sid).json()["interview"]["turns"][0]
        self.assertIsNone(turn["transcript"])  # nothing was stored
        self.reinstate(sid)
        r = self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "after the reviewer let them carry on", "source": "typed"}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)

    # ---- recording ---------------------------------------------------------------------------
    def test_recording_is_refused_after_the_end(self):
        _, _, _, ses = new_session(self.c, LIMIT)
        sid = ses["session_id"]
        self.assertEqual(self.c.put("/sessions/%s/video/0?part=0" % sid, content=b"AAAA", headers=H).status_code, 200)  # before the end
        self.end(sid)
        self.refused(self.c.put("/sessions/%s/video/1?part=0" % sid, content=b"BBBB", headers=H), "video")
        self.assertEqual(self.c.get("/sessions/%s/detail" % sid).json()["video"]["chunks"], 1)  # only what came before

    # ---- coding round ------------------------------------------------------------------------
    def test_coding_save_run_final_language_and_submit_are_refused_after_the_end(self):
        _, _, _, ses = new_session(self.c, dict(NO_KNOWLEDGE_ROUND, **LIMIT))
        sid = ses["session_id"]
        self.c.post("/sessions/%s/interview/start" % sid)
        for _ in range(3):  # through the spoken round
            self.c.post("/sessions/%s/interview/window" % sid)
            self.c.post("/sessions/%s/interview/answer" % sid, json={"transcript": "a short answer", "source": "typed"}, headers=H)
        started = self.c.post("/sessions/%s/coding/start" % sid, headers=H)
        self.assertEqual(started.status_code, 200, started.text)
        tid = started.json()["tasks"][0]["id"]
        code = "function f() { return 1; }"
        self.end(sid)
        self.refused(self.c.put("/sessions/%s/coding/code" % sid, json={"code": code, "task_id": tid}, headers=H), "save code")
        self.refused(self.c.post("/sessions/%s/coding/run" % sid, json={"code": code, "task_id": tid}, headers=H), "run code")
        self.refused(self.c.put("/sessions/%s/coding/language" % sid, json={"task_id": tid, "language": "javascript"}, headers=H), "language")
        self.refused(self.c.put("/sessions/%s/coding/final" % sid, json={"task_ids": [tid]}, headers=H), "final")
        self.refused(self.c.post("/sessions/%s/coding/submit" % sid, json={"code": code, "task_id": tid, "task_ids": [tid]}, headers=H), "submit")
        self.assertFalse(self.c.get("/sessions/%s/coding" % sid).json()["submitted"])
        self.reinstate(sid)
        self.assertEqual(self.c.put("/sessions/%s/coding/code" % sid, json={"code": code, "task_id": tid}, headers=H).status_code, 200)

    # ---- what still works --------------------------------------------------------------------
    def test_the_page_can_still_read_its_state_and_integrity_events_are_still_recorded(self):
        _, _, _, ses = new_session(self.c, dict(NO_KNOWLEDGE_ROUND, **LIMIT))
        sid = ses["session_id"]
        self.c.post("/sessions/%s/interview/start" % sid)
        self.end(sid)
        state = self.c.post("/sessions/%s/interview/start" % sid)  # a refreshed page asks where it is
        self.assertEqual((state.status_code, state.json()["session_ended"]), (200, True))
        self.assertEqual(self.c.get("/sessions/%s/progress" % sid).json()["stage"], "ended")
        before = len(self.c.get("/sessions/%s/detail" % sid).json()["integrity"]["events"])
        self.assertEqual(self.c.post("/sessions/%s/events" % sid, json={"type": "paste", "t": 99}).status_code, 200)
        self.assertEqual(len(self.c.get("/sessions/%s/detail" % sid).json()["integrity"]["events"]), before + 1)


if __name__ == "__main__":
    unittest.main()
