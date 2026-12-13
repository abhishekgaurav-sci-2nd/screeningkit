"""Voice sample and background voice checks: guard rails. The setup sample cannot be swapped once the interview started, nothing is
accepted after the screening ended, bodies are capped while read, a failing model is a 503, and re-uploading an answer cannot start
more checks than one at a time (or more than the server's cap)."""
import threading
import unittest
from unittest import mock

from helpers import HAVE_API, cleanup, make_client
from test_api import NO_KNOWLEDGE_ROUND, new_session

H = {"X-Requested-With": "screenkit"}


class SlowSpeakers:
    def __init__(self):
        self.calls, self.release = 0, threading.Event()

    def count(self, audio):
        self.calls += 1
        self.release.wait(5)
        return 1


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class VoiceGuardTests(unittest.TestCase):
    def setUp(self):
        for name in ("MIN_SECONDS_BETWEEN_CHECKS", "REFERENCE_RETRY_SECONDS", "ID_PHOTO_SECONDS"):
            patcher = mock.patch("app.api." + name, 0.0)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        _, _, _, session = new_session(self.c, dict(NO_KNOWLEDGE_ROUND, tab_switch_limit=2))
        self.sid = session["session_id"]
        self.base = "/sessions/%s" % self.sid

    def test_reuploading_an_answer_starts_one_background_check_at_a_time(self):
        speakers = SlowSpeakers()
        self.ctx.speakers = speakers
        self.c.post(self.base + "/interview/start")
        self.c.post(self.base + "/interview/window")
        for _ in range(12):  # a flood of uploads for the same answer
            self.assertEqual(self.c.put(self.base + "/interview/audio/0", content=b"audio", headers=H).status_code, 200)
        speakers.release.set()
        for _ in range(50):
            if not self.ctx.voice_checks:
                break
            threading.Event().wait(0.1)
        self.assertEqual(speakers.calls, 1)
        self.assertEqual(self.ctx.voice_checks, set())  # released when it finished

    def test_audio_upload_is_capped_without_content_length(self):
        def pieces():
            for _ in range(26):
                yield b"x" * (1024 * 1024)  # 26 MB, over the 25 MB limit
        self.c.post(self.base + "/interview/start")
        self.assertEqual(self.c.put(self.base + "/interview/audio/0", content=pieces(), headers=H).status_code, 413)


class _ShiftedClock:
    """Stands in for the `time` module inside app.api: the real time plus an offset we move forward to let the answer window run out."""

    def __init__(self):
        self.offset = 0.0

    def time(self):
        import time as real
        return real.time() + self.offset

    def sleep(self, seconds):
        import time as real
        real.sleep(seconds)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class RefreshDuringAnAnswerTests(unittest.TestCase):
    """The candidate refreshes the page in the middle of a spoken answer and the window runs out while the page is gone. Nobody can send the
    answer, and a late one is refused, so the candidate used to be stuck on 'Saving your answer'. The server now saves what it heard."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        self.sid = session["session_id"]
        self.base = "/sessions/%s" % self.sid
        self.clock = _ShiftedClock()
        patcher = mock.patch("app.api.time", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.c.post(self.base + "/interview/start")
        self.c.post(self.base + "/interview/window")  # the answer window is open

    def test_the_window_runs_out_while_the_page_is_gone_and_the_server_saves_what_it_heard(self):
        self.ctx.live_transcripts[(self.sid, 0)] = "what the server heard before the page was refreshed"
        self.clock.offset = 300 + 60  # the answer window (5 minutes) and the allowance after it have passed
        state = self.c.post(self.base + "/interview/start").json()  # the refreshed page asks where it is
        first = self.c.get(self.base + "/detail").json()["interview"]["turns"][0]
        self.assertEqual(first["transcript"], "what the server heard before the page was refreshed")
        self.assertEqual(state["question_number"], 2)  # carried on to the next question: not stuck
        self.assertNotIn((self.sid, 0), self.ctx.live_transcripts)

    def test_nothing_heard_means_no_answer_and_still_not_stuck(self):
        self.clock.offset = 300 + 60
        state = self.c.get(self.base + "/interview").json()
        self.assertEqual(state["question_number"], 2)
        first = self.c.get(self.base + "/detail").json()["interview"]["turns"][0]
        self.assertTrue(first["no_response"])

    def test_an_answer_that_arrives_too_late_keeps_only_what_the_server_heard(self):
        self.ctx.live_transcripts[(self.sid, 0)] = "heard in time"
        self.clock.offset = 300 + 60
        r = self.c.post(self.base + "/interview/answer", json={"transcript": "words sent after the deadline", "source": "speech"})
        self.assertEqual(r.status_code, 200, r.text)
        first = self.c.get(self.base + "/detail").json()["interview"]["turns"][0]
        self.assertEqual(first["transcript"], "heard in time")

    def test_the_servers_words_win_and_are_not_doubled_with_the_browsers_copy(self):
        """After a refresh the server holds the whole answer (both listening connections, joined). The browser only sends the part it heard
        after the refresh, which is already inside the server's text: the answer must not be saved twice or cut short."""
        self.ctx.live_transcripts[(self.sid, 0)] = "the part said before the refresh and the part said after it"
        r = self.c.post(self.base + "/interview/answer", json={"transcript": "and the part said after it", "source": "speech"})
        self.assertEqual(r.status_code, 200, r.text)
        first = self.c.get(self.base + "/detail").json()["interview"]["turns"][0]
        self.assertEqual((first["transcript"], first["source"]), ("the part said before the refresh and the part said after it", "whisper"))

    def test_a_typed_answer_is_kept_as_typed(self):
        self.ctx.live_transcripts[(self.sid, 0)] = "something the microphone heard"
        r = self.c.post(self.base + "/interview/answer", json={"transcript": "what I typed instead", "source": "typed"})
        self.assertEqual(r.status_code, 200, r.text)
        first = self.c.get(self.base + "/detail").json()["interview"]["turns"][0]
        self.assertEqual((first["transcript"], first["source"]), ("what I typed instead", "typed"))

class MergeHeardTests(unittest.TestCase):
    """After a refresh, the server holds the words said before it and the browser the words after it: both are kept."""

    def test_parts_are_joined_and_nothing_is_lost(self):
        from app.api import _merge_heard
        self.assertEqual(_merge_heard("first part of the answer", "second part after the refresh"), "first part of the answer second part after the refresh")
        self.assertEqual(_merge_heard("same words", "same words"), "same words")
        self.assertEqual(_merge_heard("same words", "same words and more"), "same words and more")  # the browser has the whole answer
        self.assertEqual(_merge_heard("words and more", "words"), "words and more")
        self.assertEqual(_merge_heard(None, "only the browser"), "only the browser")
        self.assertEqual(_merge_heard("only the server", None), "only the server")
        self.assertEqual(_merge_heard("", ""), "")


if __name__ == "__main__":
    unittest.main()


class FakeSpeakersWithDetails:
    def __init__(self, speakers=2, fail=False):
        self.speakers, self.fail = speakers, fail

    def details(self, audio):
        if self.fail:
            raise RuntimeError("model down")
        return {"speakers": self.speakers, "talk_seconds": [8.0, 2.5][: self.speakers], "min_seconds": 1.5}


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ReviewerSeesTheChecksTests(unittest.TestCase):
    """What the background checks leave for the reviewer: when the answer was given (not when the slow check finished), what was found,
    and which checks did not run, so a missing flag is not read as 'clean'."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        self.sid = session["session_id"]

    def detail(self):
        return self.c.get("/sessions/%s/detail" % self.sid).json()

    def test_second_voice_keeps_how_long_each_voice_talked(self):
        import time
        from app import api
        self.ctx.speakers = FakeSpeakersWithDetails(2)
        api._check_second_voice(self.ctx, self.sid, 1, b"audio", answered_at=time.time())
        d = self.detail()
        sv = d["identity"]["second_voice"]
        self.assertEqual(sv["checks"], 1)
        self.assertEqual(sv["turns"], [{"turn": 1, "speakers": 2, "talk_seconds": [8.0, 2.5]}])
        self.assertIn("second_voice", [e["type"] for e in d["integrity"]["events"]])

    def test_a_failed_check_is_counted_not_silent(self):
        import time
        from app import api
        self.ctx.speakers = FakeSpeakersWithDetails(fail=True)
        api._check_second_voice(self.ctx, self.sid, 0, b"audio", answered_at=time.time())
        second = self.detail()["identity"]["second_voice"]
        self.assertEqual(second["errors"], 1)  # "not checked" is visible, so a missing flag is not read as "clean"
        self.assertEqual(second["turns"], [])

    def test_a_skipped_check_is_counted(self):
        from app import api
        self.ctx.speakers = FakeSpeakersWithDetails(1)
        self.c.post("/sessions/%s/interview/start" % self.sid)
        self.c.post("/sessions/%s/interview/window" % self.sid)
        with mock.patch.object(api, "MAX_VOICE_CHECKS_RUNNING", 0):  # the server is "full"
            self.assertEqual(self.c.put("/sessions/%s/interview/audio/0" % self.sid, content=b"audio", headers=H).status_code, 200)
        self.assertEqual(self.detail()["identity"]["second_voice"]["skipped"], 1)
