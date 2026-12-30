#!/bin/sh
# Online hot backup of the server database.
#
# Why not cp: the database runs in WAL mode, so a file copy can capture a torn state. The sqlite3
# Python module performs a consistent online backup while the service keeps running.
#
#   backup.sh            -> /opt/stzb-backups/stzb-YYYYMMDD.db, keeps 30 days
#   backup.sh /path/db   -> explicit source
set -eu

DB="${1:-/opt/stzb-server/data/stzb_server.db}"
DIR="${STZB_BACKUP_DIR:-/opt/stzb-backups}"
KEEP_DAYS="${STZB_BACKUP_DAYS:-30}"
STAMP="$(date +%Y%m%d-%H%M)"
OUT="$DIR/stzb-$STAMP.db"

mkdir -p "$DIR"

python3 - "$DB" "$OUT" <<'PY'
import sqlite3
import sys

src_path, dst_path = sys.argv[1], sys.argv[2]
source = sqlite3.connect(src_path)
target = sqlite3.connect(dst_path)
try:
    with target:
        source.backup(target)
finally:
    target.close()
    source.close()

# The source runs in WAL mode, so the copy inherits WAL and would need a -wal partner to be
# complete. Fold it into one file: a backup that depends on a sidecar file is one you can lose.
single = sqlite3.connect(dst_path, isolation_level=None)
try:
    single.execute("PRAGMA journal_mode=DELETE")
    battles = single.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0]
    devices = single.execute("SELECT COUNT(*) FROM gate_devices").fetchone()[0]
    check = single.execute("PRAGMA integrity_check").fetchone()[0]
    print("backup ok: %s (battles=%d devices=%d integrity=%s)" % (dst_path, battles, devices, check))
finally:
    single.close()
PY

# Retention: drop backups older than KEEP_DAYS.
find "$DIR" -name 'stzb-*.db' -type f -mtime "+$KEEP_DAYS" -print -delete || true

echo "backup directory:"
ls -1t "$DIR" | head -5
