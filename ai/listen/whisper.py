"""Speech to text with faster-whisper (open source, MIT; Whisper weights MIT). Runs on CPU by default (int8).

One model per process, shared by every answer (loading it takes a few seconds). Settings: WHISPER_MODEL (small.en),
WHISPER_DEVICE (cpu), WHISPER_COMPUTE (int8). Model files download once into AI_DATA_DIR/models/whisper.
"""
from __future__ import annotations

import os
import threading
from typing import Optional

from ..shared.config import AISettings

_shared = {}
_lock = threading.Lock()


class WhisperTranscriber:
    def __init__(self, settings: Optional[AISettings] = None, model=None) -> None:
        s = settings or AISettings.from_env()
        self.settings = s
        self._model = model

    @property
    def model(self):
        if self._model is None:
            s = self.settings
            key = (s.whisper_model, s.whisper_device, s.whisper_compute)
            with _lock:
                if key not in _shared:
                    from faster_whisper import WhisperModel  # imported here: optional, heavy
                    _shared[key] = WhisperModel(s.whisper_model, device=s.whisper_device, compute_type=s.whisper_compute,
                                                download_root=os.path.join(s.data_dir, "models", "whisper"))
                self._model = _shared[key]
        return self._model

    def transcribe(self, audio, prompt: str = "") -> str:
        """Float samples at 16 kHz -> text. `prompt` (the answer so far) helps Whisper keep names and terms consistent."""
        if audio is None or len(audio) < 1600:  # under 0.1 s: nothing to transcribe
            return ""
        segments, _ = self.model.transcribe(audio, language="en", beam_size=1, vad_filter=False,
                                            condition_on_previous_text=False, initial_prompt=(prompt[-200:] or None))
        return " ".join(seg.text.strip() for seg in segments).strip()


def whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True
