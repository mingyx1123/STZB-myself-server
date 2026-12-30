#!/bin/sh
# Verify the 红度 repair: distribution, one repaired battle, and the snapshot the phone/web read.
set -eu
cd /opt/stzb-server
python3 - <<'PY'
import sqlite3
conn = sqlite3.connect("file:/opt/stzb-server/data/stzb_server.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
print("battles:", conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0])
print("hero rows by star:", conn.execute(
    "SELECT star, COUNT(*) FROM battle_heroes GROUP BY star ORDER BY star").fetchall())
print("heroes with 2-5 red:", conn.execute(
    "SELECT COUNT(*) FROM battle_heroes WHERE star BETWEEN 2 AND 5").fetchone()[0])
row = conn.execute("SELECT battle_id, atk_name, atk_advance FROM battles_v2 WHERE battle_id=1597468").fetchone()
print("repaired battle:", dict(row) if row else "missing")
print("its heroes:", conn.execute(
    "SELECT side, pos, hero_name, star FROM battle_heroes WHERE battle_id=1597468 ORDER BY side, pos"
).fetchall() and [tuple(r) for r in conn.execute(
    "SELECT side, pos, hero_name, star FROM battle_heroes WHERE battle_id=1597468 ORDER BY side, pos")])
conn.close()
PY

echo
echo "== what the phone/web snapshot now carries (top 3 players by games)"
python3 - <<'PY'
import json, urllib.request
req = urllib.request.Request("http://127.0.0.1:8790/v1/mobile/snapshot?season=X6270")
req.add_header("X-STZB-Admin", "QEqewsad+123")
with urllib.request.urlopen(req, timeout=60) as response:
    doc = json.loads(response.read().decode())
players = doc.get("players") or {}
best = []
for name, info in players.items():
    teams = info.get("teams") or []
    if teams:
        best.append((max(t.get("games") or 0 for t in teams), name, teams[0]))
best.sort(reverse=True)
for games, name, team in best[:3]:
    heroes = " ".join("%s%d红" % (h.get("name"), h.get("star") or 0) for h in team.get("heroes") or [])
    print("  %-12s games=%-4s red=%-3s %s" % (name, games, team.get("red"), heroes))
PY
