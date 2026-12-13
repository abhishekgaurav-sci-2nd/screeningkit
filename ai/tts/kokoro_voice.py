"""The interviewer's voice with Kokoro (open source, Apache-2.0): text in, natural-sounding WAV out, one sentence at a time.

Settings (defaults, configurable through AISettings / KOKORO_* variables):
  voice   "af_heart:0.6,af_nova:0.4"   a blend of two Kokoro voices (weighted average of their voice tensors)
  lang    "b"                          British English pronunciation
  speed   0.95                         varied by up to ±3% per sentence so it does not sound mechanical
Humanising (no breath sounds), added as silence after each sentence:
  0.30-0.50 s after "." or "!", 0.45-0.70 s after "?", and 0.50-0.80 s before a question.
The app speaks one sentence at a time: sentence 1 plays while sentence 2 is being made. Short acknowledgements
("Okay.", "Got it."...) and "Take your time. I'm still listening." are made in advance so they play instantly.
Room tone (-42 dB) is only added by try_it.py (the command-line tool), never in the app.

The planning part (sentences, pauses, speeds) is plain Python and tested without the model.
"""
from __future__ import annotations

import hashlib
import io
import os
import random
import re
import threading
import wave
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from ..shared.config import AISettings

SAMPLE_RATE = 24000  # Kokoro's output rate
MAX_CHARS = 1000     # one question; longer text is refused
ACKS: Dict[str, str] = {"okay": "Okay.", "got_it": "Got it.", "thanks": "Thanks.", "alright": "Alright.", "okay_thank_you": "Okay, thank you."}
STILL_LISTENING = ("still_listening", "Take your time. I'm still listening.")


@dataclass(frozen=True)
class SpokenSentence:
    text: str
    speed: float          # the base speed with this sentence's ±3% variation
    pause_after_s: float  # silence added after the sentence


def parse_blend(spec: str) -> List[Tuple[str, float]]:
    """'af_heart:0.6,af_nova:0.4' -> [('af_heart', 0.6), ('af_nova', 0.4)], weights scaled to add up to 1."""
    parts = []
    for item in spec.split(","):
        name, _, weight = item.strip().partition(":")
        if not re.fullmatch(r"[a-z]{2}_[a-z]+", name):
            raise ValueError("unknown voice name: %r" % name)
        parts.append((name, float(weight) if weight else 1.0))
    total = sum(w for _, w in parts)
    if not parts or total <= 0:
        raise ValueError("the voice blend needs at least one voice with a positive weight")
    return [(n, w / total) for n, w in parts]


def split_sentences(text: str) -> List[str]:
    """Split a question into sentences, so the first one can play while the next is being made."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text)
    return [p.strip() for p in parts if p.strip()]


def plan(text: str, base_speed: float = 0.95, seed: Optional[str] = None) -> List[SpokenSentence]:
    """Sentences with their speed and the pause after each. Repeatable: the same text always sounds the same."""
    sentences = split_sentences(text)
    rng = random.Random(hashlib.sha256((seed or text).encode()).hexdigest())
    out = []
    for i, s in enumerate(sentences):
        speed = round(base_speed * (1 + rng.uniform(-0.03, 0.03)), 4)
        nxt = sentences[i + 1] if i + 1 < len(sentences) else None
        if nxt is None:
            pause = 0.0  # the app waits 0.3 s after speaking before it opens the microphone
        elif nxt.endswith("?"):
            pause = rng.uniform(0.50, 0.80)  # before a question
        elif s.endswith("?"):
            pause = rng.uniform(0.45, 0.70)
        else:
            pause = rng.uniform(0.30, 0.50)
        out.append(SpokenSentence(s, speed, round(pause, 3)))
    return out


def to_wav(samples, sample_rate: int = SAMPLE_RATE, pause_s: float = 0.0, room_tone_db: Optional[float] = None) -> bytes:
    """Float samples (-1..1) to 16-bit mono WAV, with silence (or room tone) appended for the pause."""
    import numpy as np

    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if pause_s > 0:
        audio = np.concatenate([audio, np.zeros(int(sample_rate * pause_s), dtype=np.float32)])
    if room_tone_db is not None:  # very quiet noise, so the gaps do not sound like dead air (CLI only)
        audio = audio + np.random.default_rng(0).normal(0.0, 10 ** (room_tone_db / 20), audio.shape).astype(np.float32)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


class KokoroVoice:
    """Kokoro text-to-speech. The model (82M parameters) loads on first use and is shared by all requests."""

    def __init__(self, settings: Optional[AISettings] = None, pipeline=None) -> None:
        s = settings or AISettings.from_env()
        self.voice_spec = s.kokoro_voice
        self.blend = parse_blend(s.kokoro_voice)
        self.lang = s.kokoro_lang
        self.speed = s.kokoro_speed
        self.cache_dir = os.path.join(s.data_dir, "tts-cache")
        self._pipeline = pipeline  # injected in tests
        self._voice = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._pipeline is None:
                from kokoro import KPipeline  # imported here: optional, heavy
                self._pipeline = KPipeline(lang_code=self.lang, repo_id="hexgrad/Kokoro-82M")
            if self._voice is None:
                tensors = [self._pipeline.load_voice(name) * weight for name, weight in self.blend]
                voice = tensors[0]
                for t in tensors[1:]:
                    voice = voice + t
                self._voice = voice
        return self._pipeline, self._voice

    MAX_CACHE_BYTES = 200 * 1024 * 1024  # adaptive questions are new every time, so the cache is trimmed instead of growing forever

    def _prune_cache(self) -> None:
        """Delete the oldest cached sentences once the folder passes MAX_CACHE_BYTES (down to 80% of it)."""
        try:
            files = []
            for name in os.listdir(self.cache_dir):
                if name.endswith(".wav"):
                    st = os.stat(os.path.join(self.cache_dir, name))
                    files.append((st.st_mtime, st.st_size, name))
            total = sum(size for _, size, _ in files)
            if total <= self.MAX_CACHE_BYTES:
                return
            for _, size, name in sorted(files):
                if total <= self.MAX_CACHE_BYTES * 0.8:
                    break
                try:
                    os.remove(os.path.join(self.cache_dir, name))
                    total -= size
                except FileNotFoundError:
                    pass
        except OSError:
            pass  # a cache that cannot be trimmed is not a reason to fail a question

    def plan(self, text: str) -> List[SpokenSentence]:
        if len(text) > MAX_CHARS:
            raise ValueError("text is too long (%d characters, at most %d)" % (len(text), MAX_CHARS))
        return plan(text, self.speed)

    def synthesize(self, sentence: str, speed: Optional[float] = None, pause_s: float = 0.0, room_tone_db: Optional[float] = None) -> bytes:
        """One sentence as WAV, cached on disk by its text, voice and speed."""
        sentence = sentence.strip()
        if not sentence or len(sentence) > MAX_CHARS:
            raise ValueError("a sentence must be 1 to %d characters" % MAX_CHARS)
        speed = speed or self.speed
        key = hashlib.sha256(("%s|%s|%.4f|%.3f|%s|%s" % (self.voice_spec, self.lang, speed, pause_s, room_tone_db, sentence)).encode()).hexdigest()
        path = os.path.join(self.cache_dir, key + ".wav")
        if os.path.exists(path):
            with open(path, "rb") as fh:
                return fh.read()
        pipeline, voice = self._load()
        import numpy as np
        chunks = [np.asarray(r.audio if hasattr(r, "audio") else r[2], dtype=np.float32).reshape(-1)
                  for r in pipeline(sentence, voice=voice, speed=speed)]
        audio = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)
        data = to_wav(audio, SAMPLE_RATE, pause_s, room_tone_db)
        os.makedirs(self.cache_dir, exist_ok=True)
        tmp = "%s.%d.%s.part" % (path, os.getpid(), threading.get_ident())  # one name per writer: two writers never share a file
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)  # atomic; the last writer wins with identical bytes
        self._prune_cache()
        return data

    def sentence_audio(self, text: str, index: int) -> bytes:
        """Sentence `index` of a question, with its planned speed and pause."""
        sentences = self.plan(text)
        if not 0 <= index < len(sentences):
            raise IndexError("no sentence %d" % index)
        s = sentences[index]
        return self.synthesize(s.text, s.speed, s.pause_after_s)

    def clip(self, name: str) -> bytes:
        """A ready-made clip: an acknowledgement or 'still listening'."""
        text = ACKS.get(name) or (STILL_LISTENING[1] if name == STILL_LISTENING[0] else None)
        if text is None:
            raise KeyError(name)
        return self.synthesize(text, self.speed)

    def warm_up(self, names: Sequence[str] = tuple(ACKS) + (STILL_LISTENING[0],)) -> None:
        """Make the short clips in advance, so one plays instantly after each answer."""
        for n in names:
            self.clip(n)


def kokoro_available() -> bool:
    try:
        import kokoro  # noqa: F401
    except ImportError:
        return False
    return True
