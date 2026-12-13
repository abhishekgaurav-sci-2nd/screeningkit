#!/usr/bin/env bash
# Starts the backend (port 8000) and the web app in development mode (port 3000) with a local SQLite database.
# Create your first account once:  cd backend && .venv/bin/python -m app.cli create-admin --email you@company.com --name "Your Name"
# The demo sandbox at /demo needs no account.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x backend/.venv/bin/uvicorn ] || { echo "Run scripts/setup.sh first."; exit 1; }
[ -d frontend/node_modules ] || { echo "Run scripts/setup.sh first."; exit 1; }
(cd backend && exec .venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --reload) &
BACKEND_PID=$!
trap 'kill $BACKEND_PID 2>/dev/null || true' EXIT INT TERM
sleep 2
echo "Open http://localhost:3000  (demo sandbox: http://localhost:3000/demo)   Stop with Ctrl-C"
cd frontend && exec npm run dev
