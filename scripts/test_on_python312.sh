#!/usr/bin/env bash
# Runs the whole backend and AI test suites the way production runs them: Python 3.12, with the newest allowed versions of every
# dependency from backend/requirements.txt (or, with --locked, exactly the versions in backend/requirements.lock), against a
# PostgreSQL database. Nothing on your machine is changed: everything happens in a throwaway container.
#
#   scripts/test_on_python312.sh [--locked] [--freeze FILE]
#
#   --locked       install from backend/requirements.lock instead of resolving fresh versions
#   --freeze FILE  write the exact versions that were installed to FILE (to refresh backend/requirements.lock)
#
# Needs Docker, and a PostgreSQL with a database the tests may wipe, in TEST_DATABASE_URL as seen from the container. Use the database
# container's own address (docker inspect NAME) rather than host.docker.internal: the container can fail to reach the host over IPv6.
#   TEST_DATABASE_URL=postgresql://user:pass@172.17.0.4:5432/screenkit_test scripts/test_on_python312.sh
set -euo pipefail
cd "$(dirname "$0")/.."
LOCKED=0; FREEZE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --locked) LOCKED=1 ;;
    --freeze) FREEZE="$2"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
: "${TEST_DATABASE_URL:?set TEST_DATABASE_URL to a database the tests may wipe}"
OUT="$(mktemp -d)"
# The image the server runs: Python 3.12 with Node 22 (candidates' JavaScript runs on it).
IMAGE=screenkit-test-python312
printf 'FROM node:22-slim AS node\nFROM python:3.12-slim\nCOPY --from=node /usr/local/bin/node /usr/local/bin/node\n' | docker build -q -t "$IMAGE" - > /dev/null
set +e
docker run --rm -e TEST_DATABASE_URL -e LOCKED="$LOCKED" \
  -v "$PWD":/src:ro -v "$OUT":/out "$IMAGE" bash -euo pipefail -c '
    mkdir /work && cd /src && tar --exclude=backend/.venv --exclude=backend/data --exclude=backend/data-ngrok --exclude="__pycache__" \
      --exclude="ai/*.egg-info" -cf - backend ai | tar -xf - -C /work
    cd /work && python -m venv /venv && . /venv/bin/activate && pip install -q --upgrade pip
    if [ "$LOCKED" = 1 ]; then pip install -q -r backend/requirements.lock; else pip install -q -r backend/requirements.txt; fi
    pip install -q --no-deps ./ai && pip install -q -e "./ai[service,dev]" 2>/dev/null || pip install -q --no-deps ./ai
    rm -rf /work/ai/build  # left behind by the install above; a test checks that no stray package folder exists
    pip freeze --exclude screenkit-ai > /out/freeze.txt
    echo "== Python $(python -V | cut -d\  -f2), $(wc -l < /out/freeze.txt) packages"
    status=0
    echo "== AI features on their own"
    python -m unittest discover -s ai -t . > /tmp/ai.log 2>&1 || status=1
    grep -aE "^(Ran|OK|FAILED)|^(FAIL|ERROR):" /tmp/ai.log | head -20
    echo "== Backend on PostgreSQL"
    (cd backend && python -m unittest discover -s tests > /tmp/backend.log 2>&1) || status=1
    cp /tmp/ai.log /out/ai.log; cp /tmp/backend.log /out/backend.log
    grep -aE "^(Ran|OK|FAILED)|^(FAIL|ERROR):" /tmp/backend.log | head -40 || true
    exit $status
  '
RESULT=$?
[ -n "$FREEZE" ] && cp "$OUT/freeze.txt" "$FREEZE" && echo "Versions written to $FREEZE"
cp "$OUT"/*.log "$(dirname "${FREEZE:-/tmp/x}")/" 2>/dev/null || true
rm -rf "$OUT"
exit $RESULT
