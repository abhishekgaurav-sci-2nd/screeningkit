#!/usr/bin/env bash
# Backs up the database and the recordings of a docker compose deployment into ./backups
#   scripts/backup.sh
# Restore the database:  gunzip -c backups/db-DATE.sql.gz | docker compose exec -T db psql -U screenkit screenkit
# Restore recordings:    docker compose exec -T backend tar -xzf - -C /srv/data < backups/media-DATE.tgz
set -euo pipefail
cd "$(dirname "$0")/.."
stamp=$(date +%Y%m%d-%H%M%S)
mkdir -p backups
docker compose exec -T db pg_dump -U screenkit --no-owner screenkit | gzip > "backups/db-$stamp.sql.gz"
docker compose exec -T backend tar -czf - -C /srv/data media > "backups/media-$stamp.tgz" 2>/dev/null || echo "No recordings yet."
ls -lh backups | tail -3
