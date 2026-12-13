"""Amazon Polly voice and the Amazon Transcribe safety net, tested with fakes: no network, no AWS account."""
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone

from app.core.interview import Interview
from ai.speech_to_text.transcribe import Transcriber
from ai.voice.polly import PollyVoice, build_voice, write_samples
from ai.testing import FakeBucket, FakePolly, FakeTranscribeClient
from app.transcribe import TranscribeWorker
from helpers import HAVE_API, JD, agree, cleanup, make_client


class VoiceConfigTests(unittest.TestCase):
    def test_polly_is_off_unless_chosen_and_never_on_for_the_demo(self):
        from app.config import Config
        d = tempfile.mkdtemp(prefix="vcfg-")
        self.addCleanup(shutil.rmtree, d, True)
        self.assertIsNone(build_voice(Config.from_env({"APP_ENV": "test", "DATA_DIR": d})))
        on = Config.from_env({"APP_ENV": "test", "DATA_DIR": d, "VOICE_BACKEND": "polly", "AWS_REGION": "ap-south-1"})
        self.assertEqual((build_voice(on).voice, build_voice(on).engine), ("Kajal", "neural"))
        self.assertIsNone(build_voice(on, demo=True))
        with self.assertRaises(ValueError):
            Config.from_env({"APP_ENV": "test", "DATA_DIR": d, "VOICE_BACKEND": "robot"})


class FillInTests(unittest.TestCase):
    def test_only_an_empty_answer_is_filled_in(self):
        from app.core.interview import Turn
        iv = Interview.__new__(Interview)
        iv.turns = [Turn(0, "q1", "Q one", transcript="", source="typed", no_response=True),
                    Turn(1, "q2", "Q two", transcript="my own answer", source="speech")]
        self.assertTrue(iv.fill_transcript(0, " heard by transcribe "))
        self.assertEqual((iv.turns[0].transcript, iv.turns[0].source, iv.turns[0].no_response), ("heard by transcribe", "transcribe", False))
        self.assertFalse(iv.fill_transcript(1, "something else"))  # a real answer stays
        self.assertFalse(iv.fill_transcript(0, "again"))
        self.assertFalse(iv.fill_transcript(5, "nobody"))
        self.assertFalse(iv.fill_transcript(1, "  "))


def new_session(c):
    role = c.post("/roles", json={"job_description": JD, "title": "Voice test", "skills": ["python"], "overrides": {"mcq_count": 0, "theory_count": 0}}).json()
    inv = c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Rahul", "candidate_email": "r@example.com",
                                                              "slot_start": datetime.now(timezone.utc).isoformat()}).json()
    sid = c.post("/candidate/redeem", json={"token": inv["token"]}).json()["session_id"]
    agree(c, sid)
    return sid


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class VoiceApiTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.d = tempfile.mkdtemp(prefix="vapi-")
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_the_browser_voice_is_used_when_polly_is_off(self):
        sid = new_session(self.c)
        self.assertFalse(self.c.post("/sessions/%s/interview/start" % sid).json()["voice"])
        self.assertEqual(self.c.get("/sessions/%s/interview/voice/0" % sid).status_code, 404)

    def test_polly_reads_a_question_that_was_asked_and_failures_fall_back(self):
        self.ctx.voice = PollyVoice("Kajal", "neural", "ap-south-1", self.d, client=FakePolly())
        sid = new_session(self.c)
        state = self.c.post("/sessions/%s/interview/start" % sid).json()
        self.assertTrue(state["voice"])
        r = self.c.get("/sessions/%s/interview/voice/0" % sid)
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "audio/mpeg"))
        self.assertTrue(r.content.startswith(b"MP3:"))
        self.assertEqual(self.c.get("/sessions/%s/interview/voice/9" % sid).status_code, 404)  # not asked yet
        self.assertEqual(self.c.get("/sessions/%s/interview/voice/0" % ("0" * 32)).status_code, 404)
        self.ctx.voice = PollyVoice("Kajal", "neural", "ap-south-1", os.path.join(self.d, "empty"), client=FakePolly(fail=True))
        self.assertEqual(self.c.get("/sessions/%s/interview/voice/0" % sid).status_code, 503)

    def answer(self, sid, transcript, audio=True):
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        self.c.post(base + "/window")
        if audio:
            self.c.put(base + "/audio/0", content=b"webm-bytes")
        self.c.post(base + "/answer", json={"transcript": transcript, "source": "speech" if transcript else "typed"})

    def test_an_empty_answer_with_a_recording_is_sent_to_transcribe_and_filled_in_later(self):
        client = FakeTranscribeClient()
        worker = TranscribeWorker(self.ctx, Transcriber("bkt", "media/", "en-IN", "r", client=client, s3=FakeBucket()))
        self.ctx.transcriber = worker
        sid = new_session(self.c)
        self.answer(sid, "")
        self.assertEqual(len(client.started), 1)
        self.assertEqual(worker.run_once(), 1)
        turn = self.c.get("/sessions/%s/detail" % sid).json()["interview"]["turns"][0]
        self.assertEqual((turn["source"], turn["no_response"]), ("transcribe", False))
        self.assertIn("slow query log", turn["transcript"])
        self.assertEqual(worker.run_once(), 0)  # nothing waiting any more

    def test_answers_that_have_words_or_no_recording_are_not_sent(self):
        client = FakeTranscribeClient()
        self.ctx.transcriber = TranscribeWorker(self.ctx, Transcriber("bkt", "media/", "en-IN", "r", client=client, s3=FakeBucket()))
        self.answer(new_session(self.c), "I would check the logs first")
        self.answer(new_session(self.c), "", audio=False)
        self.assertEqual(client.started, [])
