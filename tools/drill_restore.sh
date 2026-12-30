#!/bin/sh
# Real restore drill: prove that a backup file can replace the live database.
#
# The point is not "does the copy succeed" but "did the live server actually change" - so a
# canary pass is created by the caller beforehand, and it must be gone afterwards.
#
#   powershell -NoProfile -File tools\ssh_run.ps1 -Script tools\drill_restore.sh
set -eu

LATEST=$(ls -1t /opt/stzb-backups/*.db | head -1)
echo "== backup under test: $LATEST"
ls -l "$LATEST"

count_passes() {
    python3 - "$1" <<'PY' 2>/dev/null || echo '?'
import sqlite3, sys
conn = sqlite3.connect("file:%s?mode=ro" % sys.argv[1], uri=True)
try:
    print(conn.execute("SELECT COUNT(*) FROM gate_passes").fetchone()[0])
finally:
    conn.close()
PY
}

has_canary() {
    python3 - "$1" <<'PY' 2>/dev/null || echo '?'
import sqlite3, sys
conn = sqlite3.connect("file:%s?mode=ro" % sys.argv[1], uri=True)
try:
    row = conn.execute(
        "SELECT COUNT(*) FROM gate_passes WHERE season = 'drill'").fetchone()[0]
    print(row)
finally:
    conn.close()
PY
}

LIVE=/opt/stzb-server/data/stzb_server.db

echo
echo "== 1. dry run (restores into /tmp, live service untouched)"
/opt/stzb-server/tools/restore.sh "$LATEST" --dry-run

echo
echo "== 2. guard: a call without --dry-run/--yes must be refused"
if /opt/stzb-server/tools/restore.sh "$LATEST" >/dev/null 2>&1; then
    echo "GUARD FAILED: bare restore was allowed"
    exit 1
fi
echo "guard ok: bare restore refused"

echo
echo "== 3. live database now"
echo "passes: $(count_passes "$LIVE")  canary passes: $(has_canary "$LIVE")"

echo
echo "== 4. real restore from the backup"
/opt/stzb-server/tools/restore.sh "$LATEST" --yes

echo
echo "== 5. after restore"
echo "passes: $(count_passes "$LIVE")  canary passes: $(has_canary "$LIVE")"
echo "backup passes: $(count_passes "$LATEST")"
curl -s -m 5 http://127.0.0.1:8790/v1/health || echo 'health: no response'
echo
systemctl is-active stzb-server
ls -l /opt/stzb-server/data/

echo
echo "== 6. keep only the newest pre-restore copy"
ls -1t /opt/stzb-server/data/stzb_server.db.broken-* 2>/dev/null | tail -n +2 | while read -r f; do
    rm -f "$f"
    echo "pruned $f"
done
ls -l /opt/stzb-server/data/
