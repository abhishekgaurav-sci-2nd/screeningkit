"""When is the candidate's answer finished? The listener's end-of-answer rules, as pure logic (tested without audio).

Fed one voice-activity decision per audio frame (Silero VAD, 32 ms frames at 16 kHz) and the text transcribed so far, it
decides when to send a piece of speech to Whisper and when the answer has ended. Time is audio time (frames received),
so the rules behave the same however fast the audio arrives.

By default (auto_end False) SILENCE NEVER ENDS AN ANSWER. The answer ends when the candidate presses Finish, or when max_seconds (the answer
window's time) is reached. The pieces are still sent to Whisper after every pause, so the live captions keep up, and "Take your time" still
plays after a long silence. Set LISTEN_AUTO_END=true to bring back the silence rules below (the answer then also ends by itself).

Settings (defaults, all configurable through AISettings / LISTEN_* variables):
  auto_end False           True: the silence rules below end the answer by themselves. False: only Finish or the time limit do
  vad_threshold 0.5        how confident Silero must be that a frame is speech
  pause_ms 300             a 300 ms pause sends the piece so far to Whisper
  max_piece_s 20           20 s of talking without a pause is sent anyway
  quick_silence_ms 1500    end early after 1500 ms of silence if there are at least quick_min_words (10) words and the
                           answer sounds complete (ends a sentence and does not end on "and", "because"...)
  end_silence_ms 2000      normal end of answer
  unfinished_silence_ms 3500  wait longer if they stopped on "and...", "because..."
  think_time_ms 6000       wait longer if they have only said "um" or "uh" so far
  start_timeout_s 20       no speech at all: say "Take your time. I'm still listening." once (with auto_end, end the answer after 20 s more)
  max_seconds              the longest possible answer: the answer window's remaining time
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

FILLERS = {"um", "uh", "er", "erm", "hmm", "mm", "ah", "eh", "uhm"}
UNFINISHED_WORDS = {"and", "because", "but", "so", "or", "then", "which", "that", "like", "if", "when", "with", "to", "the"}

CUT = "cut_piece"           # send the speech collected so far to Whisper
STILL_LISTENING = "still_listening"
END = "end"


@dataclass(frozen=True)
class ListenSettings:
    sample_rate: int = 16000
    frame_ms: int = 32
    vad_threshold: float = 0.5
    pause_ms: int = 300
    max_piece_s: float = 20.0
    quick_silence_ms: int = 1500  # Whisper puts a full stop after almost every piece, so this must be long enough for a thinking pause
    auto_end: bool = False  # False (default): an answer ends only when the candidate presses Finish or the time runs out; silence never ends it
    min_speech_ms: int = 250  # a click or a cough shorter than this is not the start of an answer
    quick_min_words: int = 10
    end_silence_ms: int = 2000
    unfinished_silence_ms: int = 3500
    think_time_ms: int = 6000
    start_timeout_s: float = 20.0
    max_seconds: float = 180.0


@dataclass
class Action:
    kind: str                 # CUT, STILL_LISTENING or END
    reason: str = ""          # for END: silence, quick, unfinished, think, no_response, max_time


def words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def only_fillers(text: str) -> bool:
    w = words(text)
    return bool(w) and all(x in FILLERS for x in w)


def sounds_unfinished(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    if t.endswith(("...", "…", ",", "-")):
        return True
    w = words(t)
    return bool(w) and w[-1] in UNFINISHED_WORDS


def sounds_complete(text: str) -> bool:
    t = text.strip()
    return bool(t) and t[-1] in ".!?" and not sounds_unfinished(t)


@dataclass
class Endpointer:
    """Feed it `frame(is_speech)` for every frame and `set_text()` after each piece is transcribed."""

    settings: ListenSettings = field(default_factory=ListenSettings)
    now_ms: int = 0
    text: str = ""
    heard_speech: bool = False
    ended: bool = False
    _wait_started_ms: int = 0
    _prompted: bool = False
    _last_speech_ms: Optional[int] = None
    _piece_start_ms: Optional[int] = None
    _piece_has_speech: bool = False
    _cut_this_pause: bool = False
    _speech_run_ms: int = 0  # how long the current run of speech frames has lasted

    def set_text(self, text: str) -> None:
        self.text = text

    def required_silence_ms(self) -> int:
        """How long a silence ends the answer, given what has been said so far."""
        s = self.settings
        if not words(self.text) or only_fillers(self.text):
            return s.think_time_ms
        if sounds_unfinished(self.text):
            return s.unfinished_silence_ms
        if len(words(self.text)) >= s.quick_min_words and sounds_complete(self.text):
            return s.quick_silence_ms
        return s.end_silence_ms

    def _reason(self, needed: int) -> str:
        s = self.settings
        return {s.quick_silence_ms: "quick", s.unfinished_silence_ms: "unfinished", s.think_time_ms: "think"}.get(needed, "silence")

    def frame(self, is_speech: bool) -> List[Action]:
        if self.ended:
            return []
        s = self.settings
        self.now_ms += s.frame_ms
        out: List[Action] = []

        self._speech_run_ms = self._speech_run_ms + s.frame_ms if is_speech else 0
        if is_speech and not self.heard_speech and self._speech_run_ms < s.min_speech_ms:
            is_speech = False  # too short to count yet: the wait for a first word carries on
        if is_speech:
            self.heard_speech = True
            self._last_speech_ms = self.now_ms
            self._cut_this_pause = False
            if self._piece_start_ms is None:
                self._piece_start_ms = self.now_ms - s.frame_ms
            self._piece_has_speech = True
            if self.now_ms - self._piece_start_ms >= s.max_piece_s * 1000:  # long talk without a pause: send it anyway
                out.append(Action(CUT))
                self._piece_start_ms, self._piece_has_speech = None, False
        elif not self.heard_speech:
            if self.now_ms - self._wait_started_ms >= s.start_timeout_s * 1000:
                if not self._prompted:
                    self._prompted, self._wait_started_ms = True, self.now_ms
                    out.append(Action(STILL_LISTENING))
                elif s.auto_end:
                    return self._end(out, "no_response")
        else:
            silence = self.now_ms - (self._last_speech_ms or self.now_ms)
            if silence >= s.pause_ms and self._piece_has_speech and not self._cut_this_pause:
                out.append(Action(CUT))
                self._cut_this_pause, self._piece_start_ms, self._piece_has_speech = True, None, False
            needed = self.required_silence_ms()
            if s.auto_end and silence >= needed and self._cut_this_pause:  # silence only ends an answer when auto_end is switched on
                return self._end(out, self._reason(needed))

        if self.now_ms >= s.max_seconds * 1000:
            if self._piece_has_speech:
                out.append(Action(CUT))
                self._piece_has_speech = False
            return self._end(out, "max_time")
        return out

    def _end(self, out: List[Action], reason: str) -> List[Action]:
        self.ended = True
        out.append(Action(END, reason))
        return out
