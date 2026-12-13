"""AI settings: the only place in ai/ that reads environment variables.

Variables (all optional):
  LLM_PROVIDER            bedrock (default) or openai (any OpenAI-compatible server: Ollama, vLLM, LM Studio, a hosted API).
  BEDROCK_MODEL_ID        With bedrock: a Claude or open-weight model / inference-profile id. Empty: no language model.
  LLM_BASE_URL, LLM_MODEL, LLM_API_KEY   With openai: server address (e.g. http://localhost:11434 for Ollama), model name,
                          optional key. Empty LLM_MODEL: no language model (placeholders).
  AWS_REGION, AWS_PROFILE Where and how boto3 connects (the profile on a laptop; on EC2 the instance or task role is used).
  VOICE_BACKEND           browser (default) or polly. POLLY_VOICE (default Kajal), POLLY_ENGINE (default neural).
  TRANSCRIBE_ENABLED      true to transcribe answers with Amazon Transcribe. Needs S3_BUCKET; S3_PREFIX (default media/),
                          TRANSCRIBE_LANGUAGE (default en-IN).
  AI_DATA_DIR             Folder for caches and downloaded models (default ./data-ai).
  KOKORO_VOICE, KOKORO_LANG, KOKORO_SPEED   Open-source voice: blend (default af_heart:0.6,af_nova:0.4), lang (b = British),
                          speed (0.95). See ai/tts/kokoro_voice.py.
  WHISPER_MODEL, WHISPER_DEVICE, WHISPER_COMPUTE   Open-source transcription: small.en, cpu, int8 by default.
  LISTEN_VAD_THRESHOLD, LISTEN_PAUSE_MS, LISTEN_MAX_PIECE_S, LISTEN_QUICK_SILENCE_MS, LISTEN_QUICK_MIN_WORDS,
  LISTEN_END_SILENCE_MS, LISTEN_UNFINISHED_SILENCE_MS, LISTEN_THINK_TIME_MS, LISTEN_START_TIMEOUT_S
                          LISTEN_AUTO_END (default false: an answer ends only by Finish or the time limit; true: silence can end it). End-of-answer rules (defaults 0.5, 300, 20, 1500, 10, 2000, 3500, 6000, 20), used when LISTEN_AUTO_END=true. See ai/listen/endpointing.py.
  SECOND_SPEAKER_ENABLED, HF_TOKEN   pyannote second-speaker check (off by default; the model needs a Hugging Face token).
  OBJECT_SCORE_THRESHOLD  Phone/book detection confidence (default 0.5).
  FACE_MATCH_ENABLED      Face match with ID. Off: needs candidate consent and Legal approval before it is used.
  FACE_MATCH_MODEL        sface (the only model: OpenCV, Apache-2.0, free).
  AI_SERVICE_TOKEN        The AI service only: the bearer token callers must send.
  AI_SERVICE_MAX_CONCURRENCY, AI_SERVICE_RATE_PER_MINUTE   The AI service only: limits per process (defaults 8 and 300).
  AI_SERVICE_DOCS         The AI service only: true shows interactive API docs at /docs. For local testing; never in production.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional


def _bool(value: Optional[str], default: bool = False) -> bool:
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


def _float(value: Optional[str], default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


def _int(value: Optional[str], default: int) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


@dataclass(frozen=True)
class AISettings:
    llm_provider: str = "bedrock"
    bedrock_model_id: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    aws_region: str = ""
    aws_profile: str = ""
    voice_backend: str = "browser"
    polly_voice: str = "Kajal"
    polly_engine: str = "neural"
    transcribe_enabled: bool = False
    transcribe_language: str = "en-IN"
    s3_bucket: str = ""
    s3_prefix: str = "media/"
    data_dir: str = "data-ai"
    service_token: str = ""
    service_max_concurrency: int = 8
    service_rate_per_minute: int = 300
    service_docs: bool = False  # local testing only: interactive API docs at /docs
    kokoro_voice: str = "af_heart:0.6,af_nova:0.4"
    kokoro_lang: str = "b"
    kokoro_speed: float = 0.95
    whisper_model: str = "small.en"
    whisper_device: str = "cpu"
    whisper_compute: str = "int8"
    listen_auto_end: bool = False  # LISTEN_AUTO_END: True lets silence end an answer; False (default) = only Finish or the time limit
    listen_vad_threshold: float = 0.5
    listen_pause_ms: int = 300
    listen_max_piece_s: float = 20.0
    listen_quick_silence_ms: int = 1500
    listen_quick_min_words: int = 10
    listen_end_silence_ms: int = 2000
    listen_unfinished_silence_ms: int = 3500
    listen_think_time_ms: int = 6000
    listen_start_timeout_s: float = 20.0
    second_speaker_enabled: bool = False
    hf_token: str = ""
    object_score_threshold: float = 0.5
    face_match_enabled: bool = False
    face_match_model: str = "sface"

    def listen_settings(self, max_seconds: float = 180.0):
        """The end-of-answer rules; max_seconds is the answer window's remaining time."""
        from ..listen.endpointing import ListenSettings
        return ListenSettings(auto_end=self.listen_auto_end, vad_threshold=self.listen_vad_threshold, pause_ms=self.listen_pause_ms,
                              max_piece_s=self.listen_max_piece_s, quick_silence_ms=self.listen_quick_silence_ms,
                              quick_min_words=self.listen_quick_min_words, end_silence_ms=self.listen_end_silence_ms,
                              unfinished_silence_ms=self.listen_unfinished_silence_ms, think_time_ms=self.listen_think_time_ms,
                              start_timeout_s=self.listen_start_timeout_s, max_seconds=max_seconds)

    @property
    def bedrock_enabled(self) -> bool:
        return self.llm_provider == "bedrock" and bool(self.bedrock_model_id)

    @property
    def llm_enabled(self) -> bool:
        """A language model is configured for the chosen provider."""
        if self.llm_provider == "openai":
            return bool(self.llm_base_url and self.llm_model)
        return self.bedrock_enabled

    @property
    def llm_label(self) -> str:
        """Saved with every score and question, e.g. bedrock:<model id> or openai:<model>."""
        return ("openai:" + self.llm_model) if self.llm_provider == "openai" else ("bedrock:" + self.bedrock_model_id)

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "AISettings":
        e = os.environ if env is None else env
        return cls(
            llm_provider=(e.get("LLM_PROVIDER", "bedrock").strip().lower() or "bedrock"),
            bedrock_model_id=e.get("BEDROCK_MODEL_ID", "").strip(),
            llm_base_url=e.get("LLM_BASE_URL", "").strip().rstrip("/"),
            llm_model=e.get("LLM_MODEL", "").strip(),
            llm_api_key=e.get("LLM_API_KEY", "").strip(),
            aws_region=e.get("AWS_REGION", "").strip(),
            aws_profile=e.get("AWS_PROFILE", "").strip(),
            voice_backend=e.get("VOICE_BACKEND", "browser").strip().lower() or "browser",
            polly_voice=e.get("POLLY_VOICE", "Kajal").strip() or "Kajal",
            polly_engine=e.get("POLLY_ENGINE", "neural").strip().lower() or "neural",
            transcribe_enabled=_bool(e.get("TRANSCRIBE_ENABLED")),
            transcribe_language=e.get("TRANSCRIBE_LANGUAGE", "en-IN").strip() or "en-IN",
            s3_bucket=e.get("S3_BUCKET", "").strip(),
            s3_prefix=e.get("S3_PREFIX", "media/").strip(),
            data_dir=e.get("AI_DATA_DIR", "data-ai").strip() or "data-ai",
            service_token=e.get("AI_SERVICE_TOKEN", "").strip(),
            service_max_concurrency=max(1, _int(e.get("AI_SERVICE_MAX_CONCURRENCY"), 8)),
            service_rate_per_minute=max(1, _int(e.get("AI_SERVICE_RATE_PER_MINUTE"), 300)),
            service_docs=_bool(e.get("AI_SERVICE_DOCS")),
            kokoro_voice=e.get("KOKORO_VOICE", "af_heart:0.6,af_nova:0.4").strip() or "af_heart:0.6,af_nova:0.4",
            kokoro_lang=e.get("KOKORO_LANG", "b").strip() or "b",
            kokoro_speed=_float(e.get("KOKORO_SPEED"), 0.95),
            whisper_model=e.get("WHISPER_MODEL", "small.en").strip() or "small.en",
            whisper_device=e.get("WHISPER_DEVICE", "cpu").strip() or "cpu",
            whisper_compute=e.get("WHISPER_COMPUTE", "int8").strip() or "int8",
            listen_auto_end=_bool(e.get("LISTEN_AUTO_END")),
            listen_vad_threshold=_float(e.get("LISTEN_VAD_THRESHOLD"), 0.5),
            listen_pause_ms=_int(e.get("LISTEN_PAUSE_MS"), 300),
            listen_max_piece_s=_float(e.get("LISTEN_MAX_PIECE_S"), 20.0),
            listen_quick_silence_ms=_int(e.get("LISTEN_QUICK_SILENCE_MS"), 1500),
            listen_quick_min_words=_int(e.get("LISTEN_QUICK_MIN_WORDS"), 10),
            listen_end_silence_ms=_int(e.get("LISTEN_END_SILENCE_MS"), 2000),
            listen_unfinished_silence_ms=_int(e.get("LISTEN_UNFINISHED_SILENCE_MS"), 3500),
            listen_think_time_ms=_int(e.get("LISTEN_THINK_TIME_MS"), 6000),
            listen_start_timeout_s=_float(e.get("LISTEN_START_TIMEOUT_S"), 20.0),
            second_speaker_enabled=_bool(e.get("SECOND_SPEAKER_ENABLED")),
            hf_token=e.get("HF_TOKEN", "").strip(),
            object_score_threshold=_float(e.get("OBJECT_SCORE_THRESHOLD"), 0.5),
            face_match_enabled=_bool(e.get("FACE_MATCH_ENABLED")),
            face_match_model=(e.get("FACE_MATCH_MODEL", "sface").strip().lower() or "sface"),
        )


def boto3_session(settings: Optional[AISettings] = None):  # pragma: no cover - needs boto3
    """A boto3 session from the normal credential chain (AWS_PROFILE on a laptop, the instance or task role on AWS)."""
    import boto3  # imported lazily so the rest of ai/ works without it

    s = settings or AISettings.from_env()
    return boto3.Session(profile_name=s.aws_profile or None)
