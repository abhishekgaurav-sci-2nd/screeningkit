"""Amazon Polly voice, tested with a fake Polly client: no network, no AWS account."""
import os
import shutil
import tempfile
import unittest

from ai.voice.polly import PollyVoice, write_samples
from ai.testing import FakePolly


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="voice-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.polly = FakePolly()
        self.v = PollyVoice("Kajal", "neural", "ap-south-1", self.dir, client=self.polly)

    def test_a_question_is_synthesized_once_and_then_served_from_the_cache(self):
        self.assertEqual(self.v.audio("How do you   find a slow query?"), b"MP3:How do you find a slow query?")
        self.assertEqual(self.v.audio("How do you find a slow query?"), b"MP3:How do you find a slow query?")
        self.assertEqual(len(self.polly.calls), 1)
        self.assertEqual((self.polly.calls[0]["VoiceId"], self.polly.calls[0]["Engine"], self.polly.calls[0]["LanguageCode"]),
                         ("Kajal", "neural", "en-IN"))
        self.v.audio("How do you find a slow query?", voice="Joanna")  # another voice is another recording
        self.assertEqual(len(self.polly.calls), 2)
        self.assertNotIn("LanguageCode", self.polly.calls[1])

    def test_empty_and_overlong_text_and_bad_voice_names_are_refused(self):
        for bad in ("", "   ", "x" * 3000):
            with self.assertRaises(ValueError):
                self.v.audio(bad)
        with self.assertRaises(ValueError):
            PollyVoice("../etc", "neural", "ap-south-1", self.dir)

    def test_samples_write_one_file_per_voice(self):
        out = os.path.join(self.dir, "samples")
        paths = write_samples(self.v, ["Kajal", "Joanna"], out, text="Hello there")
        self.assertEqual([os.path.basename(p) for p in paths], ["voice-kajal.mp3", "voice-joanna.mp3"])
        with open(paths[1], "rb") as fh:
            self.assertEqual(fh.read(), b"MP3:Hello there")


if __name__ == "__main__":
    unittest.main()
