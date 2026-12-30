#!/bin/sh
# Restore the server database from a backup file.
#
# Safety order: stop the service, keep the current database as .broken-<ts>, drop the stale WAL files
# (they belong to the old database and would corrupt the restored one), restore through the sqlite3
# Python API, start the service and check /v1/health.
#
#   restore.sh /opt/stzb-backups/stzb-20261204-0410.db --dry-run
#   restore.sh /opt/stzb-backups/stzb-20261204-0410.db --yes      # destructive, really restores
#
# The destructive path needs the explicit --yes word. On 2026-12-07 a CRLF-mangled flag arrived as
# "--dry-run\r", did not match, and silently ran a full restore instead; a dry run must never be one
# character away from wiping the live database.
set -eu

SRC="${1:?usage: restore.sh <backup.db> [--dry-run|--yes]}"
MODE="${2:-}"
TARGET="${STZB_DB:-/opt/stzb-server/data/stzb_server.db}"
SERVICE="${STZB_SERVICE:-stzb-server}"

[ -f "$SRC" ] || { echo "no such backup: $SRC"; exit 1; }

case "$MODE" in
    --dry-run|--yes) ;;
    *)
        echo "refusing to touch the live database: pass --dry-run to test, or --yes to restore" >&2
        echo "  got: '$MODE'" >&2
        exit 2
        ;;
esac

restore_into() {
    python3 - "$1" "$2" <<'PY'
import sqlite3
import sys

src_path, dst_path = sys.argv[1], sys.argv[2]
# Read-only source: opening a WAL-mode backup for writing creates -wal/-shm sidecars next to it.
source = sqlite3.connect("file:%s?mode=ro" % src_path, uri=True)
target = sqlite3.connect(dst_path)
try:
    with target:
        source.backup(target)
finally:
    target.close()
    source.close()
PY
}

if [ "$MODE" = "--dry-run" ]; then
    TMP="${TMPDB:-/tmp/stzb-restore-check.db}"
    rm -f "$TMP" "$TMP-wal" "$TMP-shm"
    restore_into "$SRC" "$TMP"
    python3 - "$TMP" <<'PY'
import sqlite3
import sys

conn = sqlite3.connect(sys.argv[1])
try:
    battles = conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0]
    heroes = conn.execute("SELECT COUNT(*) FROM battle_heroes").fetchone()[0]
    devices = conn.execute("SELECT COUNT(*) FROM gate_devices").fetchone()[0]
    seasons = conn.execute(
        "SELECT COALESCE(NULLIF(season,''),'unlabelled'), COUNT(*) FROM battles_v2 GROUP BY 1"
    ).fetchall()
finally:
    conn.close()
print("dry-run restore ok: battles=%d heroes=%d devices=%d" % (battles, heroes, devices))
print("seasons:", seasons)
PY
    exit 0
fi

echo "stopping $SERVICE"
systemctl stop "$SERVICE"

if [ -f "$TARGET" ]; then
    BROKEN="$TARGET.broken-$(date +%Y%m%d-%H%M%S)"
    mv "$TARGET" "$BROKEN"
    echo "kept previous database as $BROKEN"
fi
# WAL/SHM belong to the replaced database; leaving them would corrupt the restore.
rm -f "$TARGET-wal" "$TARGET-shm"

restore_into "$SRC" "$TARGET"
chown root:root "$TARGET" || true

echo "starting $SERVICE"
systemctl start "$SERVICE"
sleep 3
systemctl is-active "$SERVICE"
curl -s -m 5 http://127.0.0.1:"${STZB_PORT:-8790}"/v1/health || echo "health: no response"
