"""Hear the open-source interviewer voice (Kokoro) on your own text. Needs: pip install -e "./ai[voice]" (Python 3.12).

From the project root:
  python -m ai.tts.try_it                                    a sample question -> voice-try-it.wav (open it to listen)
  python -m ai.tts.try_it --text "Thanks. How would you start?" --out q.wav
  python -m ai.tts.try_it --voice bf_emma --speed 1.0        another voice or speed (default: af_heart:0.6,af_nova:0.4, 0.95)
  python -m ai.tts.try_it --acks                             also write the acknowledgement clips
Adds room tone at -42 dB (CLI only, as in the app's settings) unless --no-room-tone.
"""
import argparse
import os
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.shared.config import AISettings  # noqa: E402
from ai.tts.kokoro_voice import ACKS, STILL_LISTENING, KokoroVoice, kokoro_available  # noqa: E402

SAMPLE = "Thanks for joining. Let's start with a scenario. How would you speed up a nightly data load that has become twice as slow?"


def main() -> int:
    p = argparse.ArgumentParser(description="Speak text with Kokoro, sentence by sentence, with the app's pauses.")
    p.add_argument("--text", default=SAMPLE)
    p.add_argument("--voice", help="voice or blend, e.g. af_heart:0.6,af_nova:0.4")
    p.add_argument("--speed", type=float)
    p.add_argument("--out", default="voice-try-it.wav")
    p.add_argument("--acks", action="store_true")
    p.add_argument("--no-room-tone", action="store_true")
    args = p.parse_args()
    if not kokoro_available():
        print('Kokoro is not installed. Run: pip install -e "./ai[voice]" (needs Python 3.12).')
        return 1
    env = dict(os.environ)
    if args.voice:
        env["KOKORO_VOICE"] = args.voice
    if args.speed:
        env["KOKORO_SPEED"] = str(args.speed)
    voice = KokoroVoice(AISettings.from_env(env))
    tone = None if args.no_room_tone else -42.0
    import io, wave
    frames, rate = [], 24000
    for i, s in enumerate(voice.plan(args.text)):
        t = time.time()
        data = voice.synthesize(s.text, s.speed, s.pause_after_s, room_tone_db=tone)
        w = wave.open(io.BytesIO(data)); rate = w.getframerate(); frames.append(w.readframes(w.getnframes()))
        print("sentence %d (speed %.3f, pause %.2f s) made in %.2f s: %s" % (i + 1, s.speed, s.pause_after_s, time.time() - t, s.text))
    with wave.open(args.out, "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(rate); out.writeframes(b"".join(frames))
    print("Wrote", args.out)
    if args.acks:
        for name in list(ACKS) + [STILL_LISTENING[0]]:
            with open("clip-%s.wav" % name, "wb") as fh:
                fh.write(voice.clip(name))
            print("Wrote clip-%s.wav" % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
