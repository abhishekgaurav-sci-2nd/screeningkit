#!/usr/bin/env bash
# purge.sh: run the app's retention jobs: expired sign-ins, recordings older than MEDIA_RETENTION_DAYS,
# records older than RECORD_RETENTION_DAYS. (These are the real commands in backend/app/cli.py.)
# Add --dry-run to see what would be removed without deleting:  purge.sh --dry-run
set -euo pipefail

BASE=/opt/candidate-screening
APP_DIR="${APP_DIR:-$BASE/app}"
EXTRA=()
for arg in "$@"; do
  case "$arg" in
    --dry-run) EXTRA=(--dry-run) ;;
    *) echo "Usage: $0 [--dry-run]" >&2; exit 2 ;;
  esac
done

cd "$APP_DIR"
C="docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml"
run() { $C exec -T backend python -m app.cli "$@"; }

echo "== purge-sessions"; run purge-sessions   # has no --dry-run
echo "== purge-media";    run purge-media "${EXTRA[@]}"
echo "== purge-records";  run purge-records "${EXTRA[@]}"
echo "Purge finished."
