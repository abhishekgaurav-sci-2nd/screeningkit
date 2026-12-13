"""Kokoro voice: sentence plan, humanising pauses and speeds, blend parsing, caching (fake pipeline, no model)."""
import importlib.util
import io
import shutil
import tempfile
import unittest
import wave

from ai.tts.kokoro_voice import ACKS, parse_blend, plan, split_sentences

HAS_NUMPY = importlib.util.find_spec("numpy") is not None


class PlanTests(unittest.TestCase):
    def test_sentences(self):
        self.assertEqual(split_sentences("Thanks for joining.  Let's start! How would you  begin?"),
                         ["Thanks for joining.", "Let's start!", "How would you begin?"])
        self.assertEqual(split_sentences("Use v1.2 of the API. Then call it."), ["Use v1.2 of the API.", "Then call it."])

    def test_pauses_and_speeds_follow_the_settings(self):
        for seed in range(30):
            p = plan("Good. Thanks for that. Why did you choose it? Tell me more. That is all.", 0.95, seed=str(seed))
            self.assertTrue(0.30 <= p[0].pause_after_s <= 0.50)          # after "."
            self.assertTrue(0.50 <= p[1].pause_after_s <= 0.80)          # before a question
            self.assertTrue(0.45 <= p[2].pause_after_s <= 0.70)          # after "?"
            self.assertEqual(p[-1].pause_after_s, 0.0)                   # the app waits 0.3 s itself
            self.assertTrue(all(0.95 * 0.97 - 1e-9 <= s.speed <= 0.95 * 1.03 + 1e-9 for s in p))  # ±3%

    def test_the_same_text_always_sounds_the_same(self):
        self.assertEqual(plan("One. Two? Three."), plan("One. Two? Three."))

    def test_voice_blend(self):
        self.assertEqual(parse_blend("af_heart:0.6,af_nova:0.4"), [("af_heart", 0.6), ("af_nova", 0.4)])
        self.assertEqual(parse_blend("bf_emma"), [("bf_emma", 1.0)])
        with self.assertRaises(ValueError):
            parse_blend("../etc:1")


class FakeVoiceTensor:
    def __init__(self, w): self.w = w
    def __mul__(self, k): return FakeVoiceTensor(self.w * k)
    def __add__(self, o): return FakeVoiceTensor(self.w + o.w)


class FakePipeline:
    def __init__(self):
        self.calls = []
    def load_voice(self, name):
        return FakeVoiceTensor(1.0)
    def __call__(self, text, voice=None, speed=1.0):
        import numpy as np
        self.calls.append((text, round(voice.w, 6), speed))
        yield type("R", (), {"audio": np.zeros(2400, np.float32)})()


@unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
class SynthesisTests(unittest.TestCase):
    def setUp(self):
        from ai.shared.config import AISettings
        from ai.tts.kokoro_voice import KokoroVoice
        self.dir = tempfile.mkdtemp(prefix="tts-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.pipe = FakePipeline()
        self.v = KokoroVoice(AISettings(data_dir=self.dir), pipeline=self.pipe)

    def test_sentence_audio_has_the_planned_pause_and_is_cached(self):
        text = "Thanks. How would you start?"
        data = self.v.sentence_audio(text, 0)
        w = wave.open(io.BytesIO(data))
        seconds = w.getnframes() / w.getframerate()
        pause = self.v.plan(text)[0].pause_after_s
        self.assertAlmostEqual(seconds, 0.1 + pause, places=2)  # 2400 samples at 24 kHz + the pause
        self.assertEqual(self.pipe.calls[0][1], 1.0)            # blend weights add up to 1
        self.v.sentence_audio(text, 0)
        self.assertEqual(len(self.pipe.calls), 1)               # second time from the cache
        with self.assertRaises(IndexError):
            self.v.sentence_audio(text, 5)

    def test_simultaneous_first_requests_for_the_same_sentence_do_not_crash(self):
        import threading
        import time
        real = self.pipe.__call__.__func__
        class Slow(FakePipeline):  # every thread gets past the "is it cached" check before any of them writes
            def __call__(self, *a, **k):
                time.sleep(0.2)
                return real(self, *a, **k)
        self.v._pipeline = Slow()
        self.v._voice = None
        errors, results = [], []
        def go():
            try:
                results.append(self.v.sentence_audio("Thanks. How would you start?", 0))
            except Exception as exc:  # the old shared .part name made all but one writer fail
                errors.append(repr(exc))
        threads = [threading.Thread(target=go) for _ in range(6)]
        [x.start() for x in threads]
        [x.join() for x in threads]
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 6)
        self.assertEqual(len(set(results)), 1)  # all got the same audio

    def test_the_cache_is_trimmed_to_its_limit(self):
        import os
        self.v.MAX_CACHE_BYTES = 40000  # a few sentences' worth
        for i in range(12):
            self.v.synthesize("Question number %d here." % i)
        sizes = [os.path.getsize(os.path.join(self.v.cache_dir, n)) for n in os.listdir(self.v.cache_dir) if n.endswith(".wav")]
        self.assertTrue(0 < len(sizes) < 12)
        self.assertLessEqual(sum(sizes), 40000)

    def test_clips_are_made_in_advance(self):
        self.v.warm_up()
        self.assertEqual(len(self.pipe.calls), len(ACKS) + 1)
        self.v.clip("got_it")
        self.assertEqual(len(self.pipe.calls), len(ACKS) + 1)
        with self.assertRaises(KeyError):
            self.v.clip("nope")


if __name__ == "__main__":
    unittest.main()
