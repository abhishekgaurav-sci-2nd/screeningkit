"""LiveListening with a fake VAD and a fake Whisper: audio in, events out (needs numpy, no models)."""
import importlib.util
import unittest

HAS_NUMPY = importlib.util.find_spec("numpy") is not None


class LoudIsSpeech:
    """A fake VAD: loud frames are speech."""
    def prob(self, frame):
        return 1.0 if abs(frame).mean() > 0.05 else 0.0


class CannedWhisper:
    def __init__(self, *texts):
        self.texts, self.calls = list(texts), []

    def transcribe(self, audio, prompt=""):
        self.calls.append((len(audio), prompt))
        return self.texts.pop(0) if self.texts else ""


def pcm(segments):
    import numpy as np
    parts = [np.full(int(16000 * s), 0.3 if loud else 0.0, np.float32) for loud, s in segments]
    return (np.concatenate(parts) * 32767).astype("<i2").tobytes()


@unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
class LiveListeningTests(unittest.TestCase):
    def feed_all(self, live, data, chunk=3200):
        events = []
        for i in range(0, len(data), chunk):
            events += live.feed(data[i:i + chunk])
        return events

    def test_with_auto_end_speech_is_transcribed_in_pieces_and_ends_on_silence(self):
        from ai.listen.endpointing import ListenSettings
        from ai.listen.session import LiveListening
        whisper = CannedWhisper("I would check the logs", "and then the indexes")
        live = LiveListening(LoudIsSpeech(), whisper, ListenSettings(auto_end=True))
        events = self.feed_all(live, pcm([(False, 1), (True, 2), (False, 0.5), (True, 1.5), (False, 3)]))
        self.assertEqual([e["type"] for e in events], ["partial", "partial", "ended"])
        self.assertEqual(events[-1]["transcript"], "I would check the logs and then the indexes")
        self.assertEqual(events[-1]["reason"], "silence")
        self.assertEqual(whisper.calls[1][1], "I would check the logs")  # the answer so far is the prompt
        self.assertGreater(whisper.calls[0][0], 2 * 16000)  # speech plus the short lead-in kept before it

    def test_by_default_silence_does_not_end_the_answer_but_the_captions_keep_coming(self):
        from ai.listen.session import LiveListening
        whisper = CannedWhisper("I would check the logs", "and then the indexes")
        live = LiveListening(LoudIsSpeech(), whisper)  # the default: manual end
        events = self.feed_all(live, pcm([(False, 1), (True, 2), (False, 0.5), (True, 1.5), (False, 30)]))  # then 30 s of silence
        self.assertEqual([e["type"] for e in events], ["partial", "partial"])  # captions yes, "ended" no
        self.assertFalse(live.ended)
        self.assertEqual(live.finish(), "I would check the logs and then the indexes")  # the candidate presses Finish

    def test_by_default_the_time_limit_still_ends_the_answer(self):
        from ai.listen.endpointing import ListenSettings
        from ai.listen.session import LiveListening
        live = LiveListening(LoudIsSpeech(), CannedWhisper("I would check the logs"), ListenSettings(max_seconds=5))
        events = self.feed_all(live, pcm([(True, 2), (False, 10)]))
        self.assertEqual(events[-1]["type"], "ended")
        self.assertEqual(events[-1]["reason"], "max_time")

    def test_still_listening_then_no_response(self):
        from ai.listen.endpointing import ListenSettings
        from ai.listen.session import LiveListening
        live = LiveListening(LoudIsSpeech(), CannedWhisper(), ListenSettings(start_timeout_s=1, auto_end=True))
        events = self.feed_all(live, pcm([(False, 3)]))
        self.assertEqual([e["type"] for e in events], ["still_listening", "ended"])
        self.assertEqual((events[-1]["reason"], events[-1]["transcript"]), ("no_response", ""))

    def test_finish_transcribes_what_is_left(self):
        from ai.listen.session import LiveListening
        live = LiveListening(LoudIsSpeech(), CannedWhisper("still talking when time ran out"))
        self.feed_all(live, pcm([(True, 1)]))
        self.assertEqual(live.finish(), "still talking when time ran out")
        self.assertEqual(live.feed(pcm([(True, 1)])), [])  # nothing after the end


if __name__ == "__main__":
    unittest.main()
