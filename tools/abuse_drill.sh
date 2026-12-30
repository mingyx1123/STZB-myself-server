#!/bin/sh
# Prove, against the running service, that guessing a pass code or the admin key costs time.
#
# Run on the server (tools\ssh_run.ps1 does that), because the limiter keys on the client address:
# a probe from 127.0.0.1 is its own bucket and cannot lock out a real phone.
#
#   ssh_run.ps1 -Script tools/abuse_drill.sh
#
# The admin probe necessarily locks 127.0.0.1 out of the admin door for ADMIN_BACKOFF_BASE seconds.
# The limiter lives in memory by design, so the last step restarts the service and shows the lockout
# is gone - which is also the documented way to clear a false lockout.
set -eu

BASE="http://127.0.0.1:8790"
DATA=/opt/stzb-server/data/stzb_server.db
PROBE_FP="abuse-probe-$$"

echo "== limits in effect"
grep -E '^STZB_(ENROLL|ADMIN)' /opt/stzb-server/stzb.env || echo "(defaults)"

echo
echo "== 1. wrong pass code, same fingerprint"
i=1
while [ "$i" -le 7 ]; do
    code=$(curl -s -o /tmp/probe.json -w '%{http_code}' -m 10 \
        -H 'Content-Type: application/json' \
        -d "{\"code\":\"STZB-NOTAREALCODE\",\"deviceId\":\"$PROBE_FP\",\"deviceName\":\"abuse-probe\"}" \
        "$BASE/v1/gate/enroll")
    body=$(head -c 120 /tmp/probe.json)
    echo "  attempt $i -> $code  $body"
    i=$((i + 1))
done

echo
echo "== 2. a lockout is about the client, not the code: the real code is refused too"
REAL=$(python3 - "$DATA" <<'PY'
import sqlite3, sys
conn = sqlite3.connect("file:%s?mode=ro" % sys.argv[1], uri=True)
try:
    row = conn.execute("SELECT code FROM gate_passes WHERE revoked=0 AND code<>'' "
                       "ORDER BY created_at DESC LIMIT 1").fetchone()
    print(row[0] if row else "")
finally:
    conn.close()
PY
)
if [ -z "$REAL" ]; then
    echo "  no live pass code in the database, skipping"
else
    echo -n "  real code from the locked fingerprint -> "
    curl -s -o /tmp/probe2.json -w '%{http_code}\n' -m 10 -H 'Content-Type: application/json' \
        -d "{\"code\":\"$REAL\",\"deviceId\":\"$PROBE_FP\",\"deviceName\":\"abuse-probe\"}" \
        "$BASE/v1/gate/enroll"
    echo -n "  same code from a fresh fingerprint  -> "
    curl -s -o /dev/null -w '%{http_code}\n' -m 10 -H 'Content-Type: application/json' \
        -d "{\"code\":\"$REAL\",\"deviceId\":\"abuse-ok-$$\",\"deviceName\":\"abuse-ok\"}" \
        "$BASE/v1/gate/enroll"
fi

echo
echo "== 3. wrong admin key"
i=1
while [ "$i" -le 7 ]; do
    code=$(curl -s -o /dev/null -w '%{http_code}' -m 10 -H 'X-STZB-Admin: not-the-key' \
        "$BASE/v1/admin/passes")
    echo "  attempt $i -> $code"
    i=$((i + 1))
done

echo
echo "== 4. restarting the service clears the in-memory lockout"
systemctl restart stzb-server
sleep 3
set -a
. /opt/stzb-server/stzb.env
set +a
echo -n "  admin with the real key -> "
curl -s -o /dev/null -w '%{http_code}\n' -m 10 -H "X-STZB-Admin: ${STZB_ADMIN_KEY}" "$BASE/v1/admin/passes"
systemctl is-active stzb-server
curl -s -m 5 "$BASE/v1/health"
echo

echo
echo "== 5. cleaning up the probe device"
python3 - "$BASE" "$STZB_ADMIN_KEY" <<'PY'
import json, sys, urllib.error, urllib.request
base, key = sys.argv[1], sys.argv[2]

def call(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if data else "GET")
    req.add_header("X-STZB-Admin", key)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return response.status, json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        return error.code, {}

status, listing = call("/v1/admin/devices")
for device in (listing.get("devices") or []):
    if str(device.get("label") or "").startswith("abuse"):
        print("  revoking", device["deviceId"], device.get("label"))
        call("/v1/admin/devices/revoke", {"deviceId": device["deviceId"]})
print("  devices now:", len((call("/v1/admin/devices")[1].get("devices") or [])))
PY
