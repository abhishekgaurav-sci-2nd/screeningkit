"""Candidate screening backend.

The AI features live in the top-level ai/ folder as their own package (`ai`). Install it into the backend's environment
with `pip install -e ./ai` from the project root: scripts/setup.sh, CI and backend/Dockerfile do this.
"""
try:
    import ai  # noqa: F401
except ModuleNotFoundError as exc:  # an older virtual environment, or only requirements.lock installed
    if exc.name != "ai":
        raise
    raise ModuleNotFoundError(
        "The AI features package `ai` is not installed in this Python environment. From the project root run: "
        "backend/.venv/bin/pip install -e ./ai   (scripts/setup.sh does this for a fresh setup)", name="ai") from None
