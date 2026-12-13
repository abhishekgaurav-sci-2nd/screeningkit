"""Try Amazon Transcribe on a recording of your own, without the web app. Needs boto3 and AWS access to S3 and
Transcribe.

The recording is uploaded to your bucket under the same name the app uses (<prefix><session>_<turn>.webm), a job is
started, and the words are printed when it finishes (usually under a minute).

From the project root:
  python -m ai.speech_to_text.try_it --file answer.webm --bucket my-bucket
  python -m ai.speech_to_text.try_it --file answer.webm --bucket my-bucket --prefix media/ --language en-US
"""
import argparse
import os
import sys
import time
import uuid

if __package__ in (None, ""):  # also runnable as: python ai/speech_to_text/try_it.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.speech_to_text.transcribe import Transcriber  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Transcribe one WebM recording with Amazon Transcribe.")
    p.add_argument("--file", required=True, help="a .webm recording (the format the browser records)")
    p.add_argument("--bucket", required=True, help="an S3 bucket you can write to")
    p.add_argument("--prefix", default="try-it/", help="folder in the bucket (default try-it/)")
    p.add_argument("--language", default="en-IN")
    p.add_argument("--region", default=os.environ.get("AWS_REGION", "ap-south-1"))
    p.add_argument("--timeout", type=int, default=300, help="seconds to wait for the result")
    args = p.parse_args()

    t = Transcriber(args.bucket, args.prefix, args.language, args.region)
    session, turn = uuid.uuid4().hex, 0
    key = "%s%s_%d.webm" % (t.prefix, session, turn)
    try:
        with open(args.file, "rb") as fh:
            t.s3.put_object(Bucket=args.bucket, Key=key, Body=fh.read(), ContentType="audio/webm")
        print("Uploaded to s3://%s/%s" % (args.bucket, key))
        print("Started job", t.start(session, turn))
        waited = 0
        while waited < args.timeout:
            text = t.fetch(session, turn)
            if text is not None:
                print("\nTranscript:\n%s" % (text or "(nobody spoke)"))
                return 0
            time.sleep(5)
            waited += 5
            print("  still working... %d s" % waited)
        print("No result after %d s. Check the job in the AWS console." % args.timeout)
        return 1
    except Exception as exc:  # show the reason plainly: credentials, bucket access, Transcribe access
        print("Transcribe failed (%s): %s" % (type(exc).__name__, str(exc)[:300]))
        return 1


if __name__ == "__main__":
    sys.exit(main())
