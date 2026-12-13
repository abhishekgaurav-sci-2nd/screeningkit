#!/usr/bin/env bash
# Prepares a fresh copy of the project for development: Python environment, packages, web packages.
# On a network that blocks the public package servers, set the mirrors first, for example:
#   export PIP_INDEX_URL=https://your-mirror/pypi/simple   NPM_REGISTRY=https://your-mirror/npm/
set -euo pipefail
cd "$(dirname "$0")/.."
command -v python3 >/dev/null || { echo "Python 3 is needed: 3.12 (what the server runs), or at least 3.10, because backend/requirements.lock was resolved on 3.12."; exit 1; }
command -v node >/dev/null || { echo "Node.js 22 or newer is needed."; exit 1; }
python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" || { echo "Python $(python3 -V | cut -d\  -f2) is too old. Install Python 3.12 (macOS: brew install python@3.12) and run this again."; exit 1; }
echo "Backend packages..."
python3 -m venv backend/.venv
# The pip that comes with older Pythons (for example 21.2 on macOS's Python 3.9) cannot install ./ai in editable mode
# (it needs pip 21.3 or newer for a pyproject.toml-only package), so bring pip up to date first.
backend/.venv/bin/python -m pip install --quiet --upgrade ${PIP_INDEX_URL:+--index-url "$PIP_INDEX_URL"} pip
backend/.venv/bin/pip install --quiet ${PIP_INDEX_URL:+--index-url "$PIP_INDEX_URL"} -r backend/requirements.lock
backend/.venv/bin/pip install --quiet ${PIP_INDEX_URL:+--index-url "$PIP_INDEX_URL"} -e ./ai   # the AI features package
echo "Web packages (also fetches the face detection files)..."
(cd frontend && npm ci --no-audit --no-fund ${NPM_REGISTRY:+--registry "$NPM_REGISTRY"})
cat <<'MSG'

Done. Next:
  scripts/run-local.sh                   start the backend and the web app for development
  cd backend && .venv/bin/python -m app.cli create-admin --email you@company.com --name "Your Name"
MSG
