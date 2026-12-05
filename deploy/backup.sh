#!/bin/sh
# Nightly backup of the SQLite DB to Gluster. Cron on CP-DOCKER-SWARM-01, e.g.:
#   15 2 * * * /home/claude/projects/deployment-team-tools/backup.sh
set -eu
DEST=/mnt/gluster/backups/deployment-team-tools
mkdir -p "$DEST"
CID=$(docker ps -q -f name=dtt_web | head -n1)
[ -n "$CID" ] || { echo "dtt_web container not running here" >&2; exit 1; }
STAMP=$(date +%Y%m%d-%H%M)
docker exec "$CID" python -c "import sqlite3; s=sqlite3.connect('/data/scanner.db'); d=sqlite3.connect('/data/backup.db'); s.backup(d); d.close()"
docker cp "$CID:/data/backup.db" "$DEST/scanner-$STAMP.db"
docker exec "$CID" rm -f /data/backup.db
find "$DEST" -name 'scanner-*.db' -mtime +30 -delete
echo "backup ok: $DEST/scanner-$STAMP.db"
