"""Inspect how the live server database currently labels seasons."""

import sqlite3

DB = r"file:F:\code\stzb_server\data\stzb_server.db?mode=ro"
conn = sqlite3.connect(DB, uri=True)
try:
    print("season distribution:",
          conn.execute("SELECT COALESCE(NULLIF(season,''),'<empty>') s, COUNT(*) "
                       "FROM battles_v2 GROUP BY 1 ORDER BY 2 DESC").fetchall())
    print("primary key:", [(r[1], r[2]) for r in conn.execute("PRAGMA table_info(battles_v2)") if r[5] > 0])
    print("indexes:", [r[1] for r in conn.execute("PRAGMA index_list(battles_v2)")])
    lo, hi, total = conn.execute("SELECT MIN(time), MAX(time), COUNT(*) FROM battles_v2").fetchone()
    print("time range:", lo, hi, "rows", total)
    print("distinct battle_id count:", conn.execute("SELECT COUNT(DISTINCT battle_id) FROM battles_v2").fetchone()[0])
    print("hero rows:", conn.execute("SELECT COUNT(*) FROM battle_heroes").fetchone()[0])
    # span in days tells us whether several seasons could already be mixed in
    if lo and hi:
        print("span days: %.1f" % ((hi - lo) / 86400.0))
finally:
    conn.close()
