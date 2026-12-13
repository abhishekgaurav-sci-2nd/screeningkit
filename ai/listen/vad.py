"""Voice activity detection with Silero VAD (open source, MIT): is this 32 ms frame speech? One instance per answer."""
from __future__ import annotations

FRAME_SAMPLES = 512  # Silero's frame at 16 kHz (32 ms)


class SileroVAD:
    def __init__(self, model=None) -> None:
        if model is None:
            from silero_vad import load_silero_vad  # imported here: optional, needs torch
            model = load_silero_vad()
        self._model = model

    def prob(self, frame) -> float:
        """Speech probability (0..1) for 512 float samples at 16 kHz."""
        import torch
        return float(self._model(torch.from_numpy(frame), 16000).item())

    def reset(self) -> None:
        self._model.reset_states()


def silero_available() -> bool:
    try:
        import silero_vad  # noqa: F401
    except ImportError:
        return False
    return True
