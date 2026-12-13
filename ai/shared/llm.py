"""The one language-model client, shared by answer scoring and the question writer.

`complete(prompt, max_tokens, temperature)` sends a prompt to the configured provider (LLM_PROVIDER):
- bedrock (default): Claude or an open-weight model on Amazon Bedrock (BEDROCK_MODEL_ID), credentials from boto3's chain.
- openai: any OpenAI-compatible server (LLM_BASE_URL, LLM_MODEL, LLM_API_KEY) — Ollama, vLLM, LM Studio, a hosted API —
  for open-source models such as Llama, Mistral, Qwen or Gemma.
  NOT USED: we use Claude only. The openai path is kept for later; its settings are commented out in the env examples.
Tests and the AI service replace `bedrock_complete` / `openai_complete` here (one place) with fakes.
"""
from __future__ import annotations

from typing import Optional

from .config import AISettings, boto3_session

_bedrock_client = None


def _client(settings: Optional[AISettings] = None):  # pragma: no cover - needs AWS credentials, not testable here
    """One Bedrock client for the process."""
    global _bedrock_client
    if _bedrock_client is None:
        from botocore.config import Config

        s = settings or AISettings.from_env()
        session = boto3_session(s)
        region = s.aws_region or session.region_name or "us-east-1"
        _bedrock_client = session.client("bedrock-runtime", region_name=region,
                                         config=Config(retries={"max_attempts": 3, "mode": "standard"}, read_timeout=60, connect_timeout=10))
    return _bedrock_client


def bedrock_complete(prompt: str, max_tokens: int = 500, temperature: float = 0.0) -> str:  # pragma: no cover - needs AWS credentials, not testable here
    """Calls Claude on Amazon Bedrock. Needs `boto3`, AWS credentials, and BEDROCK_MODEL_ID.
    Scoring uses the defaults (short, no randomness); writing interview questions asks for longer, more varied replies."""
    response = _client().converse(
        modelId=AISettings.from_env().bedrock_model_id,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"temperature": temperature, "maxTokens": max_tokens},
    )
    return response["output"]["message"]["content"][0]["text"]


def openai_complete(prompt: str, max_tokens: int = 500, temperature: float = 0.0,
                    settings: Optional[AISettings] = None, http=None) -> str:
    """Calls an OpenAI-compatible chat completions endpoint (open models served by Ollama, vLLM and others)."""
    import httpx  # imported lazily: only needed for this provider

    s = settings or AISettings.from_env()
    headers = {"Authorization": "Bearer " + s.llm_api_key} if s.llm_api_key else {}
    body = {"model": s.llm_model, "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature, "max_tokens": max_tokens}
    client = http or httpx.Client(timeout=httpx.Timeout(120.0, connect=10.0))
    r = client.post(s.llm_base_url + "/v1/chat/completions", json=body, headers=headers)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def complete(prompt: str, max_tokens: int = 500, temperature: float = 0.0) -> str:
    """Send a prompt to the configured provider. Scoring uses the defaults; the question writer asks for longer replies."""
    s = AISettings.from_env()
    if s.llm_provider == "openai":
        return openai_complete(prompt, max_tokens=max_tokens, temperature=temperature, settings=s)
    return bedrock_complete(prompt, max_tokens=max_tokens, temperature=temperature)


def httpx_available() -> bool:
    try:
        import httpx  # noqa: F401
    except ImportError:
        return False
    return True


def ready(settings: Optional[AISettings] = None) -> bool:
    """A language model is configured and its client library is installed."""
    s = settings or AISettings.from_env()
    if not s.llm_enabled:
        return False
    return httpx_available() if s.llm_provider == "openai" else boto3_available()


def boto3_available() -> bool:
    try:
        import boto3  # noqa: F401
    except ImportError:
        return False
    return True


def check_bedrock() -> str:  # pragma: no cover - needs AWS credentials, not testable here
    """Send one tiny request and return a plain sentence about what happened. Used by `python -m app.cli bedrock-check`."""
    model = AISettings.from_env().bedrock_model_id
    if not model:
        return "BEDROCK_MODEL_ID is not set. Set it to the model or inference profile id you were given access to."
    if not boto3_available():
        return "boto3 is not installed. Run: .venv/bin/pip install boto3"
    try:
        reply = bedrock_complete("Reply with exactly: ok")
    except Exception as exc:  # report, never raise: this is a diagnostic
        return "Bedrock call failed (%s): %s" % (type(exc).__name__, str(exc)[:300])
    return "Bedrock works. Model %s replied: %s" % (model, reply.strip()[:60])
