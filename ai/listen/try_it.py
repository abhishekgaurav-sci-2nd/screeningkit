"""Try the open-source listener (Silero VAD + faster-whisper + the end-of-answer rules) with your microphone or a file.
Needs: pip install -e "./ai[listen]" (Python 3.12), and for the microphone: pip install sounddevice.

From the project root:
  python -m ai.listen.try_it --mic                  speak; it shows live captions and says why the answer ended
  python -m ai.listen.try_it --file answer.wav      a 16-bit mono WAV (any rate), fed as if live
  python -m ai.listen.try_it --mic --max-seconds 60
"""
import argparse
import os
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.listen.session import LiveListening  # noqa: E402
from ai.listen.vad import SileroVAD, silero_available  # noqa: E402
from ai.listen.whisper import WhisperTranscriber, whisper_available  # noqa: E402
from ai.shared.config import AISettings  # noqa: E402


def show(events, started):
    for e in events:
        at = time.time() - started
        if e["type"] == "partial":
            print("%6.1f s  you: %s" % (at, e["text"]))
        elif e["type"] == "still_listening":
            print("%6.1f s  [interviewer] Take your time. I'm still listening." % at)
        else:
            print("%6.1f s  ANSWER ENDED (%s)\n          %s" % (at, e["reason"], e["transcript"] or "(no answer)"))


def main() -> int:
    p = argparse.ArgumentParser(description="Live listening with Silero VAD + faster-whisper.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--mic", action="store_true")
    g.add_argument("--file")
    p.add_argument("--max-seconds", type=float, default=180)
    args = p.parse_args()
    if not (silero_available() and whisper_available()):
        print('Install the listener first: pip install -e "./ai[listen]" (Python 3.12).')
        return 1
    s = AISettings.from_env()
    print("Loading Whisper %s on %s (%s)..." % (s.whisper_model, s.whisper_device, s.whisper_compute))
    whisper = WhisperTranscriber(s)
    _ = whisper.model
    live = LiveListening(SileroVAD(), whisper, s.listen_settings(args.max_seconds))
    started = time.time()
    if args.file:
        import wave
        import numpy as np
        w = wave.open(args.file)
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32)
        if w.getnchannels() > 1:
            x = x.reshape(-1, w.getnchannels()).mean(axis=1)
        n = int(len(x) * 16000 / w.getframerate())
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
        pcm = np.concatenate([x, np.zeros(16000 * 30)]).astype("<i2").tobytes()  # silence after, so the rules can end it
        for i in range(0, len(pcm), 3200):
            show(live.feed(pcm[i:i + 3200]), started)
            if live.ended:
                return 0
        print(live.finish())
        return 0
    try:
        import sounddevice as sd
    except ImportError:
        print("For the microphone: pip install sounddevice")
        return 1
    print("Listening. Answer a question out loud (Ctrl-C to stop).")
    with sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1600) as stream:
        try:
            while not live.ended:
                data, _ = stream.read(1600)
                show(live.feed(bytes(data)), started)
        except KeyboardInterrupt:
            print("Stopped:", live.finish())
    return 0


if __name__ == "__main__":
    sys.exit(main())
