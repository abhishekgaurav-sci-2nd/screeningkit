"""Talk to the AI service (ai/service) over HTTP, behind the same interfaces the backend uses for the in-process AI.

Used when AI_SERVICE_URL is set (see main.py); otherwise the backend imports ai/ directly. Failures fall back exactly as the
in-process code does: an answer that cannot be scored goes to a person, a question that cannot be written raises
AdaptiveError (the API turns it into a "try again" message), voice errors make the browser read the question, and a
transcription error is retried by the worker.

Only what a model needs is sent: question text and rubric, the answer text, the role brief. Never names, emails or ids
other than the session and turn numbers Transcribe needs to find the recording.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from ai.answer_scoring.scorer import ScoredAnswer
from ai.question_writer.writer import AdaptiveError, Exchange, RoleBrief, WrittenQuestion

from .core.adaptive import to_question

log = logging.getLogger("screenkit")


class AIServiceError(Exception):
    """The AI service could not be reached or refused the request."""


class AIServiceClient:
    ATTEMPTS = 3

    def __init__(self, base_url: str, token: str = "", http: Optional[httpx.Client] = None, retry_delay: float = 1.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = {"Authorization": "Bearer " + token} if token else {}
        self._http = http or httpx.Client(timeout=httpx.Timeout(30.0, connect=5.0))
        self._retry_delay = retry_delay  # seconds before the second try; doubles for the third

    def request(self, method: str, path: str, json: Any = None, timeout: float = 30.0, attempts: Optional[int] = None) -> httpx.Response:
        """Up to three tries, but only when repeating is safe: the service could not be reached at all (nothing ran), or it
        said "busy" (503) or "slow down" (429), which means it did not run the request. A timeout while waiting for the
        answer is not repeated: the model may be running and a second call would only double the wait and the cost."""
        last: Optional[Exception] = None
        tries = attempts or self.ATTEMPTS  # a caller that must not wait (a camera check every 30 s) passes 1
        for attempt in range(tries):
            try:
                r = self._http.request(method, self.base_url + path, json=json, headers=self._headers, timeout=timeout)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last = exc
            except httpx.TransportError as exc:
                raise AIServiceError("AI service %s %s failed (%s)" % (method, path, type(exc).__name__)) from exc
            else:
                if r.status_code in (429, 503) and attempt < tries - 1:
                    last = None
                elif r.status_code >= 400:
                    raise AIServiceError("AI service %s %s answered %d" % (method, path, r.status_code))
                else:
                    return r
            if attempt < tries - 1:
                time.sleep(self._retry_delay * (2 ** attempt))
        raise AIServiceError("AI service unreachable (%s)" % type(last).__name__)

    def post_bytes(self, path: str, data: bytes, timeout: float = 60.0) -> httpx.Response:
        r = self._http.post(self.base_url + path, content=data, headers=self._headers, timeout=timeout)
        if r.status_code >= 400:
            raise AIServiceError("AI service POST %s answered %d" % (path, r.status_code))
        return r

    def ready(self) -> Dict[str, Any]:
        return self.request("GET", "/ready", timeout=5.0).json()


class RemoteScorer:
    """The Scorer interface (name, version, is_placeholder, score) over HTTP."""

    def __init__(self, client: AIServiceClient) -> None:
        self._client = client
        self._meta: Optional[Dict[str, Any]] = None

    def _info(self) -> Dict[str, Any]:
        if self._meta is None:
            try:
                self._meta = self._client.ready()["scorer"]
            except Exception:
                return {"name": "ai-service (unreachable)", "version": "?", "is_placeholder": False}
        return self._meta

    @property
    def name(self) -> str:
        return self._info()["name"]

    @property
    def version(self) -> str:
        return self._info()["version"]

    @property
    def is_placeholder(self) -> bool:
        return bool(self._info()["is_placeholder"])

    def score(self, question: Any, transcript: str) -> ScoredAnswer:
        if not transcript.strip():
            return ScoredAnswer(0, "No response.", [])
        body = {"question": {"id": str(question.id)[:200], "text": question.text, "rubric": list(question.rubric)}, "answer": transcript}
        try:
            data = self._client.request("POST", "/v1/score", body, timeout=90.0).json()
        except Exception as exc:
            log.warning("AI service scoring failed (%s)", type(exc).__name__)
            return ScoredAnswer(None, "The AI service could not score this answer. A person needs to rate it.", [], True)
        self._meta = data.get("scorer", self._meta)
        return ScoredAnswer(data.get("rating"), str(data.get("rationale", ""))[:600], [str(e) for e in data.get("evidence", [])][:3],
                            bool(data.get("needs_review")))


def _brief(b: RoleBrief) -> Dict[str, Any]:
    return {"title": b.title, "level": b.level, "skills": list(b.skills), "secondary_skills": list(b.secondary_skills),
            "scenario_count": b.scenario_count, "job_description": b.job_description, "notes": b.notes}


def _question(d: Dict[str, Any]) -> Any:
    fields = {k: (tuple(v) if isinstance(v, list) else v) for k, v in d.items() if k in WrittenQuestion.__dataclass_fields__}
    return to_question(WrittenQuestion(**fields))


class RemoteQuestionWriter:
    """The question writer interface (knowledge_round, first_scenario, next_scenario) over HTTP; returns backend Questions."""

    def __init__(self, client: AIServiceClient, name: str = "ai-service") -> None:
        self._client = client
        self.name = name

    def _call(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return self._client.request("POST", path, body, timeout=120.0).json()
        except Exception as exc:
            log.warning("AI service question writer failed (%s)", type(exc).__name__)
            raise AdaptiveError("The question writer did not return usable questions. Please try again.")

    def knowledge_round(self, brief: RoleBrief, mcq_count: int, theory_count: int) -> List[Any]:
        data = self._call("/v1/questions/knowledge", {"brief": _brief(brief), "mcq_count": mcq_count, "theory_count": theory_count})
        return [_question(q) for q in data["questions"]]

    def first_scenario(self, brief: RoleBrief) -> Tuple[Any, Dict[str, Any]]:
        data = self._call("/v1/questions/first", {"brief": _brief(brief)})
        return _question(data["question"]), data["decision"]

    def next_scenario(self, brief: RoleBrief, history: Sequence[Exchange]) -> Tuple[Any, Dict[str, Any]]:
        hist = [{"question": {"id": str(getattr(e.question, "id", "q"))[:200], "text": e.question.text,
                              "rubric": list(getattr(e.question, "rubric", ()))[:4]}, "answer": e.answer, "difficulty": e.difficulty}
                for e in history]
        data = self._call("/v1/questions/next", {"brief": _brief(brief), "history": hist})
        return _question(data["question"]), data["decision"]


class RemoteVoice:
    """The voice interface (audio) over HTTP. Errors make the API fall back to the browser's voice."""

    def __init__(self, client: AIServiceClient) -> None:
        self._client = client

    def audio(self, text: str, voice: Optional[str] = None) -> bytes:
        body: Dict[str, Any] = {"text": text}
        if voice:
            body["voice"] = voice
        return self._client.request("POST", "/v1/voice", body, timeout=30.0).content


class RemoteTranscriber:
    """The transcriber interface (start, fetch) over HTTP, used by TranscribeWorker."""

    def __init__(self, client: AIServiceClient) -> None:
        self._client = client

    def start(self, session_id: str, turn_index: int) -> str:
        return self._client.request("POST", "/v1/transcribe/start", {"session_id": session_id, "turn_index": turn_index}).json()["job"]

    def fetch(self, session_id: str, turn_index: int) -> Optional[str]:
        data = self._client.request("GET", "/v1/transcribe/%s/%d" % (session_id, turn_index)).json()
        if data["status"] == "running":
            return None
        if data["status"] != "done":
            raise RuntimeError("Transcribe job failed")
        return data["text"] or ""
