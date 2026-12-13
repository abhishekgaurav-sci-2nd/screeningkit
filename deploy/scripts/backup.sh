#!/usr/bin/env bash
# backup.sh: dump the PostgreSQL database from the db container into a timestamped gzip file.
# Writes to /opt/candidate-screening/backups and keeps the newest 14 files. Prints the file it wrote.
# Recordings are in S3 (not in this backup). Copy the backups off the host too (see the runbook).
set -euo pipefail

BASE=/opt/candidate-screening
APP_DIR="${APP_DIR:-$BASE/app}"
BACKUP_DIR="${BACKUP_DIR:-$BASE/backups}"
KEEP=14

cd "$APP_DIR"
mkdir -p "$BACKUP_DIR"
umask 077
OUT="$BACKUP_DIR/screenkit-$(date +%Y%m%d-%H%M%S).sql.gz"
TMP="$OUT.partial"
trap 'rm -f "$TMP"' EXIT

docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml exec -T db \
  pg_dump -U screenkit -d screenkit --no-owner --clean --if-exists | gzip > "$TMP"
[ -s "$TMP" ] || { echo "Backup is empty. Not saved." >&2; exit 1; }
gzip -t "$TMP"
mv "$TMP" "$OUT"

# Keep the newest $KEEP files, remove older ones.
ls -1t "$BACKUP_DIR"/screenkit-*.sql.gz | tail -n +"$((KEEP + 1))" | xargs -r rm -f --

echo "Backup written to $OUT"
