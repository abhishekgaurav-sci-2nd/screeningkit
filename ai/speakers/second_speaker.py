"""Does an answer recording contain more than one voice? (pyannote.audio speaker diarization; MIT code, gated weights.)

Off unless SECOND_SPEAKER_ENABLED=true and HF_TOKEN is set (the model is free but you must accept its terms on Hugging Face).
Runs after an answer is saved, never during it. A second voice becomes a logged-only integrity flag for a reviewer:
it can be a TV, a family member or a false alarm, so it never counts as a warning on its own.
"""
from __future__ import annotations

import threading
from typing import Dict, List, Optional

from ..shared.config import AISettings

MODEL = "pyannote/speaker-diarization-community-1"
MIN_SECONDS_PER_SPEAKER = 1.5  # a voice must talk at least this long to count
SAMPLE_RATE = 16000


MAX_DECODE_SECONDS = 600  # an answer is minutes at most; a small compressed file can decode to hours
ALLOWED_FORMATS = "matroska,webm,ogg,wav,mov,mp4,m4a,3gp,3g2,mj2,mp3,flac,aac"


def ffmpeg_command(source) -> list:
    """The ffmpeg command line that turns a recording (bytes or a file path) into 16 kHz mono 16-bit PCM on standard output."""
    is_bytes = isinstance(source, (bytes, bytearray))
    cmd = ["ffmpeg", "-loglevel", "error", "-protocol_whitelist", "pipe" if is_bytes else "file", "-format_whitelist", ALLOWED_FORMATS,
           "-t", str(MAX_DECODE_SECONDS), "-i", "pipe:0" if is_bytes else source,
           "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"]
    if not is_bytes:
        cmd.insert(1, "-nostdin")
    return cmd


def load_audio(source):
    """A recording (bytes, or the path of a file) as pyannote's in-memory input: {"waveform": (1, samples) float tensor,
    "sample_rate": 16000}. pyannote cannot open webm itself, so ffmpeg decodes it.

    Bytes go to ffmpeg on its standard input, so nothing is written to disk. ffmpeg is told which containers it may read and which
    protocols it may use ("pipe" for bytes, "file" for a path), so a file that is really a playlist cannot make it fetch other
    files or addresses, and it stops reading after MAX_DECODE_SECONDS."""
    import subprocess

    import numpy as np
    import torch
    is_bytes = isinstance(source, (bytes, bytearray))
    pcm = subprocess.run(ffmpeg_command(source), check=True, capture_output=True, timeout=120, input=bytes(source) if is_bytes else None).stdout
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    return {"waveform": torch.from_numpy(samples.copy()).unsqueeze(0), "sample_rate": SAMPLE_RATE}


def count_speakers_from(segments, min_seconds: float = MIN_SECONDS_PER_SPEAKER) -> int:
    """segments: [(speaker, start_s, end_s)] -> how many speakers talked long enough to count."""
    totals = {}
    for speaker, start, end in segments:
        totals[speaker] = totals.get(speaker, 0.0) + max(0.0, end - start)
    return sum(1 for t in totals.values() if t >= min_seconds)


class SecondSpeakerCheck:
    def __init__(self, settings: Optional[AISettings] = None, pipeline=None) -> None:
        self.settings = settings or AISettings.from_env()
        self._pipeline = pipeline
        self._lock = threading.Lock()  # the model loads once, and runs one answer at a time

    @property
    def enabled(self) -> bool:
        return self._pipeline is not None or (self.settings.second_speaker_enabled and bool(self.settings.hf_token))

    def _load(self):
        if self._pipeline is None:
            from pyannote.audio import Pipeline  # imported here: optional, heavy
            self._pipeline = Pipeline.from_pretrained(MODEL, token=self.settings.hf_token)
        return self._pipeline

    def talk_seconds(self, audio) -> List[float]:
        """Seconds each voice talked, longest first (every voice pyannote found, even ones too short to count). `audio` is bytes or a path."""
        loaded = load_audio(audio)
        with self._lock:  # two first requests must not load the model twice, and the pipeline is not documented as thread-safe
            result = self._load()(loaded)
        diarization = getattr(result, "speaker_diarization", result)
        totals: Dict[str, float] = {}
        for turn, _, spk in diarization.itertracks(yield_label=True):
            totals[spk] = totals.get(spk, 0.0) + max(0.0, turn.end - turn.start)
        return sorted(totals.values(), reverse=True)

    def count_speakers(self, audio) -> int:
        return sum(1 for t in self.talk_seconds(audio) if t >= MIN_SECONDS_PER_SPEAKER)
