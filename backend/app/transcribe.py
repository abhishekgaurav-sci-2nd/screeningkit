"""Amazon Transcribe as a safety net for spoken answers.

The browser listens while the candidate speaks and sends the words with the answer. Some browsers and microphones hear nothing, and
the answer would then score as "no response" although the recording holds a real answer. With TRANSCRIBE_ENABLED=true, an answer
that arrives empty but has a saved recording is sent to Amazon Transcribe in the background, and the words are filled in when the
job finishes (usually under a minute), marked as coming from Transcribe. A real answer is never overwritten.

It needs MEDIA_BACKEND=s3: Transcribe reads the recording from the bucket and writes its result next to it (`<session>_<n>_transcript.json`,
so retention and candidate deletion remove it with the recording). Jobs waiting for a result are kept in memory, so a restart of the
server forgets them; the recruiter can still play the recording. Credentials come from boto3's normal chain.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ai.speech_to_text.transcribe import Transcriber

log = logging.getLogger("screenkit")
GIVE_UP_SECONDS = 15 * 60


def apply_transcript(ctx: Any, session_id: str, turn_index: int, text: str) -> bool:
    """Fill the words into the saved session, under the same lock and save as a web request."""
    from .context import SESSIONS, begin_request, finish, reset, set_actor
    unit, tokens = begin_request(ctx)
    ok = False
    try:
        set_actor("transcribe")
        s = SESSIONS.get(session_id)
        changed = bool(s) and s["interview"].fill_transcript(turn_index, text)
        if changed:
            ctx.audit("answer.transcribed", session_id, {"turn": turn_index})
        ok = True
        return changed
    finally:
        try:
            finish(unit, ok)
        finally:
            reset(tokens)


class TranscribeWorker:
    """Keeps the jobs that are waiting and fills each answer in when its job finishes."""

    def __init__(self, ctx: Any, transcriber: Any, clock: Any = time.time) -> None:
        self.ctx = ctx
        self.transcriber = transcriber
        self.clock = clock
        self._pending: List[Tuple[str, int, float]] = []
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def enqueue(self, session_id: str, turn_index: int) -> None:
        """Start a job for an answer that arrived empty. Never raises: a failure only means the answer stays empty."""
        try:
            self.transcriber.start(session_id, turn_index)
        except Exception as exc:
            log.warning("transcription for session %s turn %d could not start (%s)", session_id, turn_index, type(exc).__name__)
            return
        with self._lock:
            self._pending.append((session_id, turn_index, self.clock()))

    def run_once(self) -> int:
        with self._lock:
            pending, self._pending = self._pending, []
        keep: List[Tuple[str, int, float]] = []
        filled = 0
        for sid, idx, started in pending:
            try:
                text = self.transcriber.fetch(sid, idx)
            except Exception as exc:
                log.warning("transcription for session %s turn %d failed (%s)", sid, idx, type(exc).__name__)
                continue
            if text is None:
                if self.clock() - started < GIVE_UP_SECONDS:
                    keep.append((sid, idx, started))
                continue
            if text and apply_transcript(self.ctx, sid, idx, text):
                filled += 1
        with self._lock:
            self._pending = keep + self._pending
        return filled

    def start(self, every_seconds: int = 10) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            while True:
                time.sleep(every_seconds)
                try:
                    self.run_once()
                except Exception:
                    log.exception("transcription check failed")

        self._thread = threading.Thread(target=loop, name="transcribe", daemon=True)
        self._thread.start()


def build_transcriber(cfg: Any, demo: bool = False) -> Optional[Transcriber]:
    if demo or not getattr(cfg, "transcribe_enabled", False):
        return None
    return Transcriber(cfg.s3_bucket, cfg.s3_prefix, cfg.transcribe_language, cfg.aws_region)
