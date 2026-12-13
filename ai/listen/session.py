"""One live answer: raw microphone audio in, events out.

Feed it 16-bit mono PCM at 16 kHz (any chunk size). Each 32 ms frame goes to Silero VAD; speech is collected into pieces,
and each piece goes to Whisper when the end-of-answer rules say so (a 300 ms pause, or 20 s of talk). Events:
  {"type": "partial", "text": ...}          the answer so far (for live captions)
  {"type": "still_listening"}               no speech for 20 s: the app plays "Take your time. I'm still listening."
  {"type": "ended", "reason": ..., "transcript": ...}   the answer is over (silence, quick, unfinished, think,
                                            no_response or max_time)
"""
from __future__ import annotations

from collections import deque
from typing import Any, Dict, List, Optional

from .endpointing import CUT, END, STILL_LISTENING, Endpointer, ListenSettings

FRAME_SAMPLES = 512
FRAME_BYTES = FRAME_SAMPLES * 2
PREROLL_FRAMES = 6  # ~0.2 s kept before speech starts, so the first syllable is not cut


class LiveListening:
    def __init__(self, vad: Any, transcriber: Any, settings: Optional[ListenSettings] = None) -> None:
        self.vad = vad
        self.transcriber = transcriber
        self.endpointer = Endpointer(settings or ListenSettings())
        self._pending = bytearray()
        self._piece: List[Any] = []
        self._preroll: deque = deque(maxlen=PREROLL_FRAMES)
        self._texts: List[str] = []

    @property
    def transcript(self) -> str:
        return " ".join(t for t in self._texts if t).strip()

    @property
    def ended(self) -> bool:
        return self.endpointer.ended

    def feed(self, pcm16: bytes) -> List[Dict[str, Any]]:
        import numpy as np
        events: List[Dict[str, Any]] = []
        self._pending.extend(pcm16)
        while len(self._pending) >= FRAME_BYTES and not self.ended:
            raw = bytes(self._pending[:FRAME_BYTES])
            del self._pending[:FRAME_BYTES]
            frame = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            speech = self.vad.prob(frame) >= self.endpointer.settings.vad_threshold
            if speech and not self._piece:
                self._piece.extend(self._preroll)
                self._preroll.clear()
            if self._piece or speech:
                self._piece.append(frame)
            else:
                self._preroll.append(frame)
            for action in self.endpointer.frame(speech):
                if action.kind == CUT:
                    self._transcribe_piece()
                    events.append({"type": "partial", "text": self.transcript})
                elif action.kind == STILL_LISTENING:
                    events.append({"type": "still_listening"})
                elif action.kind == END:
                    events.append({"type": "ended", "reason": action.reason, "transcript": self.transcript})
        return events

    def _transcribe_piece(self) -> None:
        import numpy as np
        if not self._piece:
            return
        audio = np.concatenate(self._piece)
        self._piece = []
        text = self.transcriber.transcribe(audio, prompt=self.transcript)
        if text:
            self._texts.append(text)
        self.endpointer.set_text(self.transcript)

    def finish(self) -> str:
        """The answer window closed or the candidate pressed Finish: transcribe what is left and return the answer."""
        if not self.ended and self._piece:
            self._transcribe_piece()
        self.endpointer.ended = True
        return self.transcript
