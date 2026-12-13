"""Amazon Transcribe, tested with fake Transcribe and S3 clients: no network, no AWS account."""
import unittest

from ai.speech_to_text.transcribe import Transcriber
from ai.testing import FakeBucket, FakeTranscribeClient


class TranscriberTests(unittest.TestCase):
    def test_a_job_reads_the_recording_and_writes_next_to_it(self):
        client = FakeTranscribeClient()
        t = Transcriber("bkt", "media", "en-IN", "ap-south-1", client=client, s3=FakeBucket())
        t.start("a" * 32, 1)
        job = client.started[0]
        self.assertEqual(job["Media"]["MediaFileUri"], "s3://bkt/media/%s_1.webm" % ("a" * 32))
        self.assertEqual((job["OutputBucketName"], job["OutputKey"], job["MediaFormat"]), ("bkt", "media/%s_1_transcript.json" % ("a" * 32), "webm"))

    def test_an_already_started_job_is_fine(self):
        class Conflict(FakeTranscribeClient):
            def start_transcription_job(self, **kw):
                err = Exception("exists")
                err.response = {"Error": {"Code": "ConflictException"}}
                raise err
        Transcriber("bkt", "media/", "en-IN", "r", client=Conflict(), s3=FakeBucket()).start("a" * 32, 0)

    def test_fetch_waits_then_returns_the_words_or_raises(self):
        for status in ("QUEUED", "IN_PROGRESS"):
            self.assertIsNone(Transcriber("bkt", "media/", "en-IN", "r", client=FakeTranscribeClient(status), s3=FakeBucket()).fetch("a" * 32, 0))
        self.assertIn("slow query log", Transcriber("bkt", "media/", "en-IN", "r", client=FakeTranscribeClient(), s3=FakeBucket()).fetch("a" * 32, 0))
        with self.assertRaises(RuntimeError):
            Transcriber("bkt", "media/", "en-IN", "r", client=FakeTranscribeClient("FAILED"), s3=FakeBucket()).fetch("a" * 32, 0)


if __name__ == "__main__":
    unittest.main()
