#!/bin/sh
# Prove the deployed server parses battles without the stzb_watcher checkout.
#
# The deploy used to ship /opt/stzb-server/watcher (realtime_writer.py + world_scene + 5 MB of CSVs)
# and import the parser from it. This drill deletes that directory, restarts the service, ingests a
# synthetic battle over HTTP, checks the rows, and removes them again.
#
#   powershell -NoProfile -File tools\ssh_run.ps1 -Script tools\verify_parser_deploy.sh
set -eu

BASE=http://127.0.0.1:8790
DB=/opt/stzb-server/data/stzb_server.db
BID=990001

set -a
. /opt/stzb-server/stzb.env
set +a

echo "== 1. the watcher checkout must be gone (or is about to be)"
if [ -d /opt/stzb-server/watcher ]; then
    rm -rf /opt/stzb-server/watcher
    echo "   removed /opt/stzb-server/watcher"
else
    echo "   already absent"
fi

echo
echo "== 2. the parser package and its data ship with the server"
cd /opt/stzb-server
python3 - <<'PY'
import os
import stzb_server.parser as parser
data = os.path.join(os.path.dirname(parser.__file__), "data")
print("   heroes:", len(parser.hero_names()), " skills:", len(parser.skill_names()))
print("   hero 100442:", parser.hero_name(100442))
print("   skill 200001:", parser.skill_name(200001))
print("   data dir:", data, sorted(os.listdir(data)))
PY

echo
echo "== 3. restart and ingest a battle through the HTTP API"
systemctl restart stzb-server
sleep 3
python3 - <<'PY'
import json, os, sqlite3, urllib.request

base = "http://127.0.0.1:8790"
token = os.environ["STZB_SERVER_TOKEN"]
battle = {
    "battle_id": 990001, "time": 1793800000, "result": 1,
    "attack_name": "解析攻", "defend_name": "解析守",
    "attack_all_hero_info": "100442,40,9000,8000,10;100526,40,9000,7000,10;100619,40,9000,6000,10;",
    "defend_all_hero_info": "100587,40,9000,5000,10;",
    "attack_advance": "1,0,0,0,0,0;2,0,0,0,0,0;0,0,0,0,0,0;",
    "defend_advance": "0,0,0,0,0,0;0,0,0,0,0,0;0,0,0,0,0,0;",
    "all_skill_info": "1,200001,10,200002,10;1,200003,10,200004,10;1,200005,10,200006,10;"
                      "1,200007,10,200008,10;1,200009,10,200010,10;1,200011,10,200012,10;",
    "fight_type": 0, "npc": 0,
}
body = json.dumps({"season": "parser-check",
                   "items": [{"msg_id": 10, "payload": [0, [battle]],
                              "source": "deploy-check.json"}]}).encode()
request = urllib.request.Request(base + "/v1/ingest", data=body, method="POST")
request.add_header("Content-Type", "application/json")
request.add_header("Authorization", "Bearer " + token)
with urllib.request.urlopen(request, timeout=20) as response:
    print("   ingest ->", response.read().decode())

print()
print("== 4. what actually landed in the database")
conn = sqlite3.connect("file:/opt/stzb-server/data/stzb_server.db?mode=ro", uri=True)
try:
    print("   battle row:", conn.execute(
        "SELECT battle_id, season, atk_name, def_name, atk_hero1_id, def_hero1_id, result_desc "
        "FROM battles_v2 WHERE battle_id=990001").fetchone())
    print("   heroes:", conn.execute(
        "SELECT side, pos, hero_id, hero_name, level FROM battle_heroes "
        "WHERE battle_id=990001 ORDER BY side, pos").fetchall())
    print("   attendance:", conn.execute(
        "SELECT battle_id, player_name, role FROM attendance WHERE battle_id=990001").fetchall())
finally:
    conn.close()
PY

echo
echo "== 5. removing the test rows again"
python3 - <<'PY'
import sqlite3
conn = sqlite3.connect('/opt/stzb-server/data/stzb_server.db')
try:
    for table in ("battle_heroes", "attendance", "wuxun_log", "power_log", "battles_v2"):
        conn.execute("DELETE FROM %s WHERE battle_id=990001" % table)
    conn.commit()
    print("   deleted, battles left:", conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0])
finally:
    conn.close()
PY

echo
echo "== 6. live snapshot still builds"
curl -s -m 20 -H "Authorization: Bearer ${STZB_SERVER_TOKEN}" \
    "$BASE/v1/mobile/snapshot?season=unlabelled" -o /tmp/snapshot.json
python3 - <<'PY'
import json
doc = json.load(open("/tmp/snapshot.json", encoding="utf-8"))
print("   season:", doc.get("season"), "players:", doc.get("playerCount"), "bytes:", len(open("/tmp/snapshot.json","rb").read()))
PY
systemctl is-active stzb-server
curl -s -m 5 "$BASE/v1/health"
echo
