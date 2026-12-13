"""Try the Amazon Polly interviewer voice, without the web app. Needs boto3 and AWS access to Polly.

From the project root:
  python -m ai.voice.try_it                                   reads a sample question with the Kajal voice
  python -m ai.voice.try_it --text "How do you find a slow query?" --voice Joanna --out question.mp3
  python -m ai.voice.try_it --voices Kajal Joanna Matthew     one sample file per voice, to compare them
"""
import argparse
import os
import sys
import tempfile

if __package__ in (None, ""):  # also runnable as: python ai/voice/try_it.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.voice.polly import SAMPLE, PollyVoice, write_samples  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Turn question text into an MP3 with Amazon Polly.")
    p.add_argument("--text", default=SAMPLE)
    p.add_argument("--voice", default="Kajal")
    p.add_argument("--engine", default="neural")
    p.add_argument("--region", default=os.environ.get("AWS_REGION", "ap-south-1"))
    p.add_argument("--out", default="voice-try-it.mp3", help="where to write the MP3")
    p.add_argument("--voices", nargs="+", help="write one sample per voice instead (into ./voice-samples)")
    args = p.parse_args()

    cache = tempfile.mkdtemp(prefix="polly-cache-")
    voice = PollyVoice(args.voice, args.engine, args.region, cache)
    try:
        if args.voices:
            for path in write_samples(voice, args.voices, "voice-samples", text=args.text):
                print("Wrote", path)
            return 0
        audio = voice.audio(args.text)
    except Exception as exc:  # show the reason plainly: missing credentials, no Polly access, bad voice name
        print("Polly failed (%s): %s" % (type(exc).__name__, str(exc)[:300]))
        return 1
    with open(args.out, "wb") as fh:
        fh.write(audio)
    print("Wrote %s (%d bytes, voice %s). Open it to listen." % (args.out, len(audio), args.voice))
    return 0


if __name__ == "__main__":
    sys.exit(main())
