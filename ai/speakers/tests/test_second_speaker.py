"""Second-speaker counting (fake diarization, no model) and the off-by-default switch."""
import unittest

from ai.shared.config import AISettings
from ai.speakers.second_speaker import SecondSpeakerCheck, count_speakers_from


class SecondSpeakerTests(unittest.TestCase):
    def test_short_blips_do_not_count(self):
        segs = [("A", 0, 10), ("B", 10.0, 10.8), ("A", 11, 20), ("C", 20, 22)]
        self.assertEqual(count_speakers_from(segs), 2)  # B spoke 0.8 s only

    def test_off_unless_enabled_with_a_token(self):
        self.assertFalse(SecondSpeakerCheck(AISettings()).enabled)
        self.assertFalse(SecondSpeakerCheck(AISettings(second_speaker_enabled=True)).enabled)
        self.assertTrue(SecondSpeakerCheck(AISettings(second_speaker_enabled=True, hf_token="hf_x")).enabled)

    def test_pipeline_gets_decoded_audio_not_a_path(self):
        """pyannote cannot open the browser's webm answers, so the audio is decoded with ffmpeg first."""
        import importlib.util
        import shutil
        if not (shutil.which("ffmpeg") and importlib.util.find_spec("torch")):
            self.skipTest("needs ffmpeg and torch")
        import math, os, struct, tempfile, wave
        path = os.path.join(tempfile.mkdtemp(), "answer.webm")
        wav = path[:-5] + ".wav"
        with wave.open(wav, "wb") as w:  # 1 s of a 440 Hz tone at 24 kHz
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 24000))) for i in range(24000)))
        import subprocess
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-c:a", "libopus", path], check=True)
        seen = {}

        class Diarization:
            def itertracks(self, yield_label=False):
                return iter([])

        def pipeline(audio):
            seen["audio"] = audio
            return Diarization()
        self.assertEqual(SecondSpeakerCheck(AISettings(), pipeline=pipeline).count_speakers(path), 0)
        self.assertEqual(seen["audio"]["sample_rate"], 16000)
        self.assertEqual(tuple(seen["audio"]["waveform"].shape)[0], 1)
        self.assertAlmostEqual(seen["audio"]["waveform"].shape[1] / 16000, 1.0, delta=0.1)


class FfmpegCommandTests(unittest.TestCase):
    def test_bytes_are_read_from_standard_input_with_only_the_pipe_protocol(self):
        from ai.speakers.second_speaker import ALLOWED_FORMATS, MAX_DECODE_SECONDS, ffmpeg_command
        cmd = ffmpeg_command(b"recording")
        self.assertEqual(cmd[cmd.index("-protocol_whitelist") + 1], "pipe")
        self.assertEqual(cmd[cmd.index("-i") + 1], "pipe:0")
        self.assertEqual(cmd[cmd.index("-format_whitelist") + 1], ALLOWED_FORMATS)
        self.assertEqual(cmd[cmd.index("-t") + 1], str(MAX_DECODE_SECONDS))
        self.assertNotIn("recording", " ".join(map(str, cmd)))  # the content never appears on the command line

    def test_a_path_may_only_use_the_file_protocol(self):
        from ai.speakers.second_speaker import ffmpeg_command
        cmd = ffmpeg_command("/tmp/answer.webm")
        self.assertEqual(cmd[cmd.index("-protocol_whitelist") + 1], "file")
        self.assertIn("-nostdin", cmd)


if __name__ == "__main__":
    unittest.main()
