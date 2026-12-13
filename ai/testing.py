"""Fakes for testing code that uses the AI features, with no network and no AWS account.

Used by the ai/ tests and by the backend's tests (public on purpose, so nobody imports from ai/*/tests).
"""
import io
import json


class FakePolly:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def synthesize_speech(self, **kw):
        if self.fail:
            raise RuntimeError("AccessDeniedException")
        self.calls.append(kw)
        return {"AudioStream": io.BytesIO(b"MP3:" + kw["Text"].encode())}


class FakeTranscribeClient:
    def __init__(self, status="COMPLETED"):
        self.status, self.started = status, []

    def start_transcription_job(self, **kw):
        self.started.append(kw)

    def get_transcription_job(self, TranscriptionJobName):
        return {"TranscriptionJob": {"TranscriptionJobStatus": self.status, "FailureReason": "bad audio"}}


class FakeBucket:
    def __init__(self, text="I would start by looking at the slow query log."):
        self.text = text

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(json.dumps({"results": {"transcripts": [{"transcript": self.text}]}}).encode())}
