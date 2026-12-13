#!/usr/bin/env bash
# Packs the whole project into one archive, ready to move to another system. It is written NEXT TO the project
# folder, not inside it. Installed packages and builds are left out (they are rebuilt on the new system), and so is
# local data (database, recordings, demo) unless you pass --with-data.
#   scripts/export.sh [--with-data]
# On the new system:  tar -xzf candidate-screening-DATE.tar.gz && cd candidate-screening && scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
name=$(basename "$PWD")
out="../${name}-$(date +%Y%m%d).tar.gz"
excludes=(--exclude="$name/backend/.venv" --exclude="$name/frontend/node_modules" --exclude="$name/frontend/.next"
          --exclude="$name/frontend/.next-dev" --exclude="$name/frontend/.next-build" --exclude="$name/frontend/.next-ngrok" --exclude="$name/frontend/public/mediapipe"
          --exclude="$name/backups" --exclude="$name/.env" --exclude='__pycache__' --exclude='*.pyc' --exclude='.DS_Store')
[ "${1:-}" = "--with-data" ] || excludes+=(--exclude="$name/backend/data" --exclude="$name/backend/data-ngrok")
tar -czf "$out" -C .. "${excludes[@]}" "$name"
echo "Wrote $(cd .. && pwd)/$(basename "$out")  ($(du -h "$out" | cut -f1))"
echo "Left out: installed packages, builds, face detection files (re-downloaded by npm), .env (secrets)$( [ "${1:-}" = "--with-data" ] || echo ", local data")."
