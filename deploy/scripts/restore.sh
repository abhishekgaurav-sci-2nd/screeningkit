#!/usr/bin/env bash
# restore.sh: restore the database from a backup file made by backup.sh. THIS REPLACES THE CURRENT DATA.
# Usage:  restore.sh /opt/candidate-screening/backups/screenkit-YYYYMMDD-HHMMSS.sql.gz --yes
# Refuses to run without --yes. The web and backend containers are stopped during the restore and started again.
set -euo pipefail

BASE=/opt/candidate-screening
APP_DIR="${APP_DIR:-$BASE/app}"
FILE=""
YES=0
for arg in "$@"; do
  case "$arg" in
    --yes) YES=1 ;;
    -*) echo "Unknown option: $arg" >&2; exit 2 ;;
    *) FILE="$arg" ;;
  esac
done

if [ -z "$FILE" ]; then echo "Usage: $0 BACKUP_FILE.sql.gz --yes" >&2; exit 2; fi
[ -f "$FILE" ] || { echo "No such file: $FILE" >&2; exit 1; }
if [ "$YES" -ne 1 ]; then
  echo "This replaces the current database with $FILE." >&2
  echo "Run again with --yes to continue." >&2
  exit 1
fi
gzip -t "$FILE"

cd "$APP_DIR"
C="docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml"
$C stop caddy web backend
gunzip -c "$FILE" | $C exec -T db psql -U screenkit -d screenkit -v ON_ERROR_STOP=1 --single-transaction
$C up -d
echo "Restored from $FILE. Check /ready (see the runbook)."
