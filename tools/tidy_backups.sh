#!/bin/sh
# Housekeeping for the backup directory: remove stale WAL sidecars and prove a fresh backup is a
# single self-contained file.
set -eu

DIR=/opt/stzb-backups
echo "== before"
ls -l "$DIR"

echo
echo "== removing stale sidecars (they belong to backups opened for writing before this fix)"
find "$DIR" -name 'stzb-*.db-wal' -delete -print || true
find "$DIR" -name 'stzb-*.db-shm' -delete -print || true

echo
echo "== fresh backup"
/opt/stzb-server/tools/backup.sh

echo
echo "== after"
ls -l "$DIR"
NEW=$(ls -1t "$DIR"/stzb-*.db | head -1)
echo "newest: $NEW"
python3 - "$NEW" <<'PY'
import sqlite3, sys
conn = sqlite3.connect("file:%s?mode=ro" % sys.argv[1], uri=True)
try:
    print("journal_mode:", conn.execute("PRAGMA journal_mode").fetchone()[0])
    print("integrity:", conn.execute("PRAGMA integrity_check").fetchone()[0])
    print("battles:", conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0])
    print("passes:", conn.execute("SELECT COUNT(*) FROM gate_passes").fetchone()[0])
finally:
    conn.close()
PY
ls -l "$DIR"
