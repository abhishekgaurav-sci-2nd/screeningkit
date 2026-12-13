"""Amazon Transcribe: turn a recorded answer into words.

Starts a transcription job for a recording in S3 and reads the result back. The job writes its result next to the
recording (`<session>_<n>_transcript.json`). Credentials come from boto3's normal chain (AWS_PROFILE on a laptop, the
instance role on EC2). boto3 is imported only when a call is made, so the rest of ai/ works without it.

The backend's app/transcribe.py decides which answers to send here and fills in the words when a job finishes.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from ..shared.config import boto3_session


class Transcriber:
    def __init__(self, bucket: str, prefix: str, language: str, region: str, client: Any = None, s3: Any = None) -> None:
        self.bucket = bucket
        self.prefix = prefix if not prefix or prefix.endswith("/") else prefix + "/"
        self.language = language
        self._region = region
        self._client = client
        self._s3 = s3

    def _session(self):
        return boto3_session()

    @property
    def client(self) -> Any:
        if self._client is None:
            s = self._session()
            self._client = s.client("transcribe", region_name=self._region or s.region_name or None)
        return self._client

    @property
    def s3(self) -> Any:
        if self._s3 is None:
            s = self._session()
            self._s3 = s.client("s3", region_name=self._region or s.region_name or None)
        return self._s3

    @staticmethod
    def job_name(session_id: str, turn_index: int) -> str:
        return "screenkit-%s-%d" % (session_id, turn_index)

    def _out_key(self, session_id: str, turn_index: int) -> str:
        return "%s%s_%d_transcript.json" % (self.prefix, session_id, turn_index)

    def start(self, session_id: str, turn_index: int) -> str:
        name = self.job_name(session_id, turn_index)
        try:
            self.client.start_transcription_job(
                TranscriptionJobName=name, LanguageCode=self.language, MediaFormat="webm",
                Media={"MediaFileUri": "s3://%s/%s%s_%d.webm" % (self.bucket, self.prefix, session_id, turn_index)},
                OutputBucketName=self.bucket, OutputKey=self._out_key(session_id, turn_index))
        except Exception as exc:
            if getattr(exc, "response", {}).get("Error", {}).get("Code") != "ConflictException":  # already started: fine
                raise
        return name

    def fetch(self, session_id: str, turn_index: int) -> Optional[str]:
        """None while the job is running, the words when it is done ("" when nobody spoke). Raises when the job failed."""
        job = self.client.get_transcription_job(TranscriptionJobName=self.job_name(session_id, turn_index))["TranscriptionJob"]
        status = job["TranscriptionJobStatus"]
        if status in ("QUEUED", "IN_PROGRESS"):
            return None
        if status != "COMPLETED":
            raise RuntimeError("Transcribe job failed: %s" % str(job.get("FailureReason", status))[:200])
        body = self.s3.get_object(Bucket=self.bucket, Key=self._out_key(session_id, turn_index))["Body"].read()
        transcripts = json.loads(body).get("results", {}).get("transcripts") or [{}]
        return str(transcripts[0].get("transcript", "")).strip()

    def check(self) -> str:  # pragma: no cover - needs a real account
        try:
            self.client.list_transcription_jobs(MaxResults=1)
        except Exception as exc:
            return "Transcribe call failed (%s): %s" % (type(exc).__name__, str(exc)[:300])
        return "Transcribe works. Language %s, results written to bucket %s." % (self.language, self.bucket)
