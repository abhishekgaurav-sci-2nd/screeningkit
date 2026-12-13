"""Settings that come from the environment (the same code runs everywhere, only these values change).

Variables (all optional in development):
  APP_ENV               development (default) or production. Production refuses to start with unsafe defaults.
  DATABASE_URL          PostgreSQL URL, for example postgresql://user:password@host:5432/screenkit. Required in production.
  DATA_DIR              Folder for recordings and the demo database. Default: backend/data
  DEMO_ENABLED          mounts the separate demo sandbox under /demo. On by default in development, off by default in production (set true to ask for it).
  SECRET_KEY            Long random text (32+ characters). Encrypts authenticator secrets in the database. Required in
                        production. Keep it safe: losing it means staff must set up their authenticator app again.
  COOKIE_SECURE         true (default in production) sends the sign-in cookie over HTTPS only.
  SESSION_HOURS         Longest a staff sign-in lasts. Default 12.
  IDLE_MINUTES          Sign out after this long without activity. Default 120.
  MFA_POLICY            none (default: authenticator app optional), admins (required for admins) or all.
  MEDIA_RETENTION_DAYS  Recordings older than this are removed by `python -m app.cli purge-media`. Default 60 (0 = keep).
  RECORD_RETENTION_DAYS Candidate records older than this are removed by `purge-records`. Default 365 (0 = keep).
  AUTH_DISABLED         true skips staff sign-in. Development and tests only. Refused in production.
  FRONTEND_URL          Public address of the web app, used in invite links the API returns.
  PRIVACY_NOTICE_URL    Where the welcome page's "privacy notice" link goes (the company's own page, https://...). Empty: the app's own draft page, /privacy.
  CORS_ORIGINS          Extra allowed origins, comma separated (normally none: the browser calls the web app only).
  CODE_RUNNER           piston (candidates' code runs in a sandbox container) or node (local subprocess, development
                        only). Default: piston when PISTON_URL is set, otherwise node. Production requires piston.
  PISTON_URL            Address of the Piston sandbox, for example http://piston:2000 (private network only).
  ALLOW_UNSAFE_RUNNER   true lets production use the node runner anyway. Not recommended: it is not a hardened sandbox.
  BEDROCK_MODEL_ID, AWS_REGION   Optional. Turns on AI scoring (see ai/answer_scoring/scorer.py).
  MEDIA_BACKEND, S3_BUCKET, S3_PREFIX, S3_REGION, S3_ACCELERATE, S3_KMS_KEY_ID   Recordings in a folder (local) or an S3 bucket (see app/media.py).
  EMAIL_BACKEND         none (default: share the link by hand) or ses (Amazon SES emails the invitation and reminders).
  EMAIL_FROM, EMAIL_REPLY_TO, SES_REGION   The verified sender address, an optional reply address, and the SES region (default AWS_REGION).
  VOICE_BACKEND         browser (default) or polly (Amazon Polly reads the questions, with the browser voice as the fallback).
  POLLY_VOICE, POLLY_ENGINE   Voice name (default Kajal) and engine (default neural).
  TRANSCRIBE_ENABLED, TRANSCRIBE_LANGUAGE   Amazon Transcribe fills in answers the browser could not hear (needs MEDIA_BACKEND=s3).
  AI_SERVICE_URL        Optional. Address of the AI service (ai/service), for example http://ai:8100 on a private network.
                        Set: scoring, the question writer, Polly and Transcribe run there (backend/app/ai_client.py).
                        Not set: they run inside this process, as before.
  VOICE_PIPELINE        browser (default: browser or Polly voice, browser speech recognition) or open (Kokoro voice,
                        Silero VAD + faster-whisper listening, see app/voice_pipeline.py). Falls back to browser if unavailable.
  AI_SERVICE_TOKEN      The shared bearer token for the AI service. Required in production when AI_SERVICE_URL is set.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional, Tuple

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # .../backend


def normalize_db_url(url: str) -> str:
    """Accept the usual postgres:// and postgresql:// forms and use the installed psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _bool(value: Optional[str], default: bool) -> bool:
    return default if value is None or value == "" else value.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Config:
    env: str
    database_url: str
    data_dir: str
    demo_enabled: bool
    frontend_url: str
    cors_origins: Tuple[str, ...]
    secret_key: str = ""
    cookie_secure: bool = False
    allow_past_slots: bool = False  # ALLOW_PAST_SLOTS: tests and demo data may make invitations for a time that has passed; a real server may not
    session_hours: float = 12.0
    idle_minutes: float = 120.0
    mfa_policy: str = "none"
    auth_disabled: bool = False
    media_retention_days: int = 60  # decided: recordings are deleted after 60 days
    record_retention_days: int = 365
    media_backend: str = "local"  # where recordings live: "local" (a folder in DATA_DIR) or "s3" (an AWS S3 bucket)
    s3_bucket: str = ""
    s3_prefix: str = "media/"
    s3_region: str = ""  # defaults to AWS_REGION
    s3_kms_key_id: str = ""  # encrypt recordings with this KMS key (an alias like alias/screening-recordings, or a key ARN); empty: S3-managed keys
    s3_accelerate: bool = False  # sign playback links with S3 Transfer Acceleration (turn it on for the bucket first)
    aws_region: str = ""  # AWS_REGION: the default region for Polly and Transcribe
    email_backend: str = "none"  # "none" (links are shared by hand) or "ses" (Amazon SES sends the invitation and reminders)
    email_from: str = ""
    email_reply_to: str = ""
    ses_region: str = ""  # defaults to AWS_REGION
    voice_backend: str = "browser"  # who reads the questions aloud: "browser" (its built-in voice) or "polly" (Amazon Polly)
    polly_voice: str = "Kajal"  # an Indian English neural voice
    polly_engine: str = "neural"
    transcribe_enabled: bool = False  # transcribe answers with Amazon Transcribe when the browser heard nothing (needs MEDIA_BACKEND=s3)
    transcribe_language: str = "en-IN"
    code_runner: str = "node"
    piston_url: str = ""
    allow_unsafe_runner: bool = False
    ai_service_url: str = ""  # the AI service (ai/service); empty = run AI in this process
    ai_service_token: str = ""
    privacy_notice_url: str = ""  # empty: the app's own draft notice at /privacy
    voice_pipeline: str = "browser"  # "open": Kokoro + Silero VAD + faster-whisper (app/voice_pipeline.py)

    @property
    def production(self) -> bool:
        return self.env == "production"

    @property
    def media_dir(self) -> str:
        return os.path.join(self.data_dir, "media")

    @property
    def demo_media_dir(self) -> str:
        return os.path.join(self.data_dir, "demo", "media")

    @property
    def demo_database_url(self) -> str:
        return "sqlite:///" + os.path.join(self.data_dir, "demo", "demo.db")

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Config":
        e = os.environ if env is None else env
        app_env = e.get("APP_ENV", "development").strip().lower()
        data_dir = e.get("DATA_DIR") or os.path.join(BACKEND_DIR, "data")
        default_db = "sqlite:///" + os.path.join(data_dir, "screenkit.db")
        cfg = cls(
            env=app_env,
            database_url=normalize_db_url(e.get("DATABASE_URL") or default_db),
            data_dir=data_dir,
            demo_enabled=_bool(e.get("DEMO_ENABLED"), app_env != "production"),  # the public demo sandbox is off in production unless it is asked for
            frontend_url=e.get("FRONTEND_URL", "http://localhost:3000"),
            allow_past_slots=_bool(e.get("ALLOW_PAST_SLOTS"), False),
            privacy_notice_url=e.get("PRIVACY_NOTICE_URL", "").strip(),
            cors_origins=tuple(o.strip() for o in e.get("CORS_ORIGINS", "").split(",") if o.strip()),
            secret_key=e.get("SECRET_KEY", "") or ("development-only-secret-key-do-not-use-in-production" if app_env != "production" else ""),
            cookie_secure=_bool(e.get("COOKIE_SECURE"), app_env == "production"),
            session_hours=float(e.get("SESSION_HOURS", "12")),
            idle_minutes=float(e.get("IDLE_MINUTES", "120")),
            mfa_policy=e.get("MFA_POLICY", "none").strip().lower(),
            auth_disabled=_bool(e.get("AUTH_DISABLED"), False),
            media_retention_days=int(e.get("MEDIA_RETENTION_DAYS", "60")),
            record_retention_days=int(e.get("RECORD_RETENTION_DAYS", "365")),
            media_backend=e.get("MEDIA_BACKEND", "local").strip().lower() or "local",
            s3_bucket=e.get("S3_BUCKET", "").strip(),
            s3_prefix=e.get("S3_PREFIX", "media/").strip(),
            s3_accelerate=_bool(e.get("S3_ACCELERATE"), False),
            s3_kms_key_id=(e.get("S3_KMS_KEY_ID") or "").strip(),
            s3_region=(e.get("S3_REGION") or e.get("AWS_REGION") or "").strip(),
            aws_region=e.get("AWS_REGION", "").strip(),
            email_backend=e.get("EMAIL_BACKEND", "none").strip().lower() or "none",
            email_from=e.get("EMAIL_FROM", "").strip(),
            email_reply_to=e.get("EMAIL_REPLY_TO", "").strip(),
            ses_region=(e.get("SES_REGION") or e.get("AWS_REGION") or "").strip(),
            voice_backend=e.get("VOICE_BACKEND", "browser").strip().lower() or "browser",
            polly_voice=e.get("POLLY_VOICE", "Kajal").strip() or "Kajal",
            polly_engine=e.get("POLLY_ENGINE", "neural").strip().lower() or "neural",
            transcribe_enabled=_bool(e.get("TRANSCRIBE_ENABLED"), False),
            transcribe_language=e.get("TRANSCRIBE_LANGUAGE", "en-IN").strip() or "en-IN",
            code_runner=e.get("CODE_RUNNER", "").strip().lower() or ("piston" if e.get("PISTON_URL") else "node"),
            piston_url=e.get("PISTON_URL", "").strip(),
            allow_unsafe_runner=_bool(e.get("ALLOW_UNSAFE_RUNNER"), False),
            ai_service_url=e.get("AI_SERVICE_URL", "").strip().rstrip("/"),
            ai_service_token=e.get("AI_SERVICE_TOKEN", "").strip(),
            voice_pipeline=e.get("VOICE_PIPELINE", "browser").strip().lower() or "browser",
        )
        cfg.validate(bool(e.get("DATABASE_URL")))
        return cfg

    def validate(self, database_url_given: bool = True) -> None:
        if self.env not in ("development", "production", "test"):
            raise ValueError("APP_ENV must be development, production or test")
        if self.mfa_policy not in ("none", "admins", "all"):
            raise ValueError("MFA_POLICY must be none, admins or all")
        if self.media_backend not in ("local", "s3"):
            raise ValueError("MEDIA_BACKEND must be local or s3")
        if self.media_backend == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET must be set when MEDIA_BACKEND is s3")
        if self.s3_accelerate and "." in self.s3_bucket:
            raise ValueError("S3_ACCELERATE needs a bucket name without dots")
        if self.email_backend not in ("none", "ses"):
            raise ValueError("EMAIL_BACKEND must be none or ses")
        if self.email_backend == "ses" and "@" not in self.email_from:
            raise ValueError("EMAIL_FROM must be a verified sender address when EMAIL_BACKEND is ses")
        if self.voice_backend not in ("browser", "polly"):
            raise ValueError("VOICE_BACKEND must be browser or polly")
        if self.polly_engine not in ("neural", "standard", "long-form", "generative"):
            raise ValueError("POLLY_ENGINE must be neural, standard, long-form or generative")
        if self.transcribe_enabled and self.media_backend != "s3":
            raise ValueError("TRANSCRIBE_ENABLED needs MEDIA_BACKEND=s3 (Amazon Transcribe reads the recordings from the bucket)")
        if self.code_runner not in ("node", "piston"):
            raise ValueError("CODE_RUNNER must be node or piston")
        if self.code_runner == "piston" and not self.piston_url:
            raise ValueError("PISTON_URL must be set when CODE_RUNNER is piston")
        if self.privacy_notice_url and not self.privacy_notice_url.startswith(("https://", "http://", "/")):
            raise ValueError("PRIVACY_NOTICE_URL must start with https://, http:// or /")
        if self.voice_pipeline not in ("browser", "open"):
            raise ValueError("VOICE_PIPELINE must be browser or open")
        if self.ai_service_url and not self.ai_service_url.startswith(("http://", "https://")):
            raise ValueError("AI_SERVICE_URL must start with http:// or https://")
        if not self.production:
            return
        problems = []
        if not database_url_given or self.database_url.startswith("sqlite"):
            problems.append("DATABASE_URL must point at PostgreSQL in production")
        if len(self.secret_key) < 32:
            problems.append("SECRET_KEY must be set to at least 32 random characters in production")
        if self.auth_disabled:
            problems.append("AUTH_DISABLED must not be set in production")
        if self.ai_service_url and len(self.ai_service_token) < 32:
            problems.append("AI_SERVICE_TOKEN must be set to at least 32 random characters in production when AI_SERVICE_URL is set")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must not be false in production")
        if self.code_runner != "piston" and not self.allow_unsafe_runner:
            problems.append("CODE_RUNNER must be piston in production (candidates' code needs a sandbox container); "
                            "set PISTON_URL, or ALLOW_UNSAFE_RUNNER=true to accept the risk")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
