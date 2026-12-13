#!/usr/bin/env bash
# update.sh: pull the latest code, rebuild the images, restart, and wait for the backend's /ready.
# Run on the host:  /opt/candidate-screening/app/deploy/scripts/update.sh
# Migrations run automatically at start. Take a backup first (it does this for you).
set -euo pipefail

BASE=/opt/candidate-screening
APP_DIR="${APP_DIR:-$BASE/app}"
cd "$APP_DIR"
C="docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml"

echo "Current version: $(git rev-parse --short HEAD)"
"$APP_DIR/deploy/scripts/backup.sh"
git pull --ff-only
TOKEN="$(grep -E '^AI_SERVICE_TOKEN=' .env 2>/dev/null | tail -1 | cut -d= -f2-)"
if [ "${#TOKEN}" -lt 32 ]; then
  echo "STOPPED before the rebuild: AI_SERVICE_TOKEN in $APP_DIR/.env is missing or shorter than 32 characters." >&2
  echo "This version runs the AI in its own container, which refuses to start without it. Add a line like:" >&2
  echo "  AI_SERVICE_TOKEN=\$(python3 -c \"import secrets; print(secrets.token_urlsafe(48))\")   (paste the printed value)" >&2
  echo "then run this script again. The new code is already pulled; nothing was restarted." >&2
  exit 1
fi
$C up -d --build --remove-orphans

echo "Waiting for the backend (up to 5 minutes)..."
for _ in $(seq 1 60); do
  if $C exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=3)" >/dev/null 2>&1; then
    echo "OK: backend is ready. Now running version $(git rev-parse --short HEAD)."
    $C ps
    exit 0
  fi
  sleep 5
done
echo "FAILED: backend is not ready. Read the log: $C logs --tail 100 backend" >&2
echo "To go back, see Rollback in docs/deploy-ec2.md." >&2
exit 1
