"""The interviewer's voice with Amazon Polly: question text in, an MP3 out.

Off by default (VOICE_BACKEND=browser): the browser's own voice reads the questions. With VOICE_BACKEND=polly the web app asks this
server for the audio of each question and falls back to the browser voice if anything goes wrong, so a Polly outage never stops a
candidate. Each question is synthesized once per voice and kept in DATA_DIR/voice-cache, so a question costs a fraction of a cent
the first time and nothing after that. Credentials come from boto3's normal chain (AWS_PROFILE on a laptop, the instance role on EC2).
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
from typing import Any, List, Optional

from ..shared.config import boto3_session

MAX_CHARS = 2900  # Polly accepts 3000 characters per request
_VOICE = re.compile(r"^[A-Za-z]{2,30}$")
_BILINGUAL = {"Kajal", "Aditi"}  # these voices speak Hindi and Indian English: ask for English explicitly
SAMPLE = ("Hello, I am your interviewer today. Please explain how you would find and fix a service that is slow only at peak hours. "
          "Take a moment, then answer in your own words.")


class PollyVoice:
    def __init__(self, voice: str, engine: str, region: str, cache_dir: str, client: Any = None) -> None:
        if not _VOICE.match(voice):
            raise ValueError("POLLY_VOICE must be a Polly voice name such as Kajal")
        self.voice = voice
        self.engine = engine
        self._region = region
        self.cache_dir = cache_dir
        self._client = client
        self._lock = threading.Lock()

    @property
    def client(self) -> Any:
        if self._client is None:  # imported late so the app runs without boto3 when Polly is not used
            session = boto3_session()
            self._client = session.client("polly", region_name=self._region or session.region_name or None)
        return self._client

    def _path(self, voice: str, text: str) -> str:
        digest = hashlib.sha256(("%s|%s|%s" % (self.engine, voice, text)).encode("utf-8")).hexdigest()
        return os.path.join(self.cache_dir, digest + ".mp3")

    def audio(self, text: str, voice: Optional[str] = None) -> bytes:
        """MP3 bytes for the text, from the cache when this exact text was spoken before."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("nothing to say")
        if len(text) > MAX_CHARS:
            raise ValueError("the question is too long to read aloud")
        voice = voice or self.voice
        path = self._path(voice, text)
        try:
            with open(path, "rb") as fh:
                return fh.read()
        except FileNotFoundError:
            pass
        args = dict(Text=text, OutputFormat="mp3", VoiceId=voice, Engine=self.engine)
        if voice in _BILINGUAL:
            args["LanguageCode"] = "en-IN"
        data = self.client.synthesize_speech(**args)["AudioStream"].read()
        with self._lock:
            os.makedirs(self.cache_dir, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        return data

    def check(self) -> str:  # pragma: no cover - needs a real account
        try:
            size = len(self.audio("This is a test of the interviewer voice."))
        except Exception as exc:
            return "Polly call failed (%s): %s" % (type(exc).__name__, str(exc)[:300])
        return "Polly works. Voice %s (%s) returned %d bytes of audio." % (self.voice, self.engine, size)


def build_voice(cfg: Any, demo: bool = False) -> Optional[PollyVoice]:
    """The Polly voice for the live system, or None (browser voice, or the demo sandbox, which never calls AWS)."""
    if demo or getattr(cfg, "voice_backend", "browser") != "polly":
        return None
    return PollyVoice(cfg.polly_voice, cfg.polly_engine, cfg.aws_region, os.path.join(cfg.data_dir, "voice-cache"))


def write_samples(voice: PollyVoice, voices: List[str], folder: str, text: str = SAMPLE) -> List[str]:
    """One MP3 per voice, so the team can listen and choose. Returns the file paths."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for name in voices:
        path = os.path.join(folder, "voice-%s.mp3" % name.lower())
        with open(path, "wb") as fh:
            fh.write(voice.audio(text, voice=name))
        paths.append(path)
    return paths
