"""Repair 红度 on battles that were ingested before the level fix.

`battles_v2` keeps the raw `atk_advance` / `def_advance` strings, so the correct levels can be
recomputed without asking any phone to upload again - which matters because the phone deletes a
packet once the server accepts it.

    py tools/backfill_red.py --db data\\stzb_server.db --dry-run
    py tools/backfill_red.py --db /opt/stzb-server/data/stzb_server.db --yes

It only writes `battle_heroes.star`, and only rows whose value actually differs.
"""

import argparse
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def levels(advance):
    """红度 per hero position, from the same rule the parser now uses."""
    values = []
    for index, segment in enumerate(str(advance or "").split(";")):
        if index == 0 or index > 3:
            continue
        first = segment.split(",")[0].strip()
        values.append(min(5, int(first)) if first.isdigit() else 0)
    return values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--yes", action="store_true", help="write; without it nothing changes")
    args = parser.parse_args()

    if not os.path.isfile(args.db):
        raise SystemExit("no such database: %s" % args.db)

    conn = sqlite3.connect(args.db, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        # The exported schema does not carry the *_total_star columns (the writer only fills columns
        # that exist), so they are updated only when present.
        columns = {row[1] for row in conn.execute("PRAGMA table_info(battles_v2)")}
        totals = {side: column for side, column in (("atk", "atk_total_star"),
                                                    ("def", "def_total_star"))
                  if column in columns}
        rows = conn.execute(
            "SELECT battle_id, atk_advance, def_advance FROM battles_v2").fetchall()
        print("battles:", len(rows), "| total columns:", sorted(totals.values()) or "none")

        updates = []
        for row in rows:
            for side, column in (("atk", "atk_advance"), ("def", "def_advance")):
                expected = levels(row[column])
                stored = [r["star"] for r in conn.execute(
                    "SELECT star FROM battle_heroes WHERE battle_id=? AND side=? ORDER BY pos",
                    (row["battle_id"], side)).fetchall()]
                if not stored:
                    continue
                if stored == expected[:len(stored)]:
                    continue
                updates.append((row["battle_id"], side, stored, expected[:len(stored)],
                                sum(expected)))

        print("hero rows needing repair: %d" % sum(len(u[2]) for u in updates))
        print("battles affected: %d" % len({(u[0], u[1]) for u in updates}))
        for battle_id, side, before, after, new_total in updates[:8]:
            print("  %s %s %s -> %s (total -> %s)" % (battle_id, side, before, after, new_total))
        if not updates:
            print("nothing to do")
            return 0
        if not args.yes:
            print("dry run: nothing written (pass --yes to apply)")
            return 0

        changed = 0
        for battle_id, side, before, after, new_total in updates:
            for pos, star in enumerate(after):
                if before[pos] == star:
                    continue
                conn.execute("UPDATE battle_heroes SET star=? WHERE battle_id=? AND side=? AND pos=?",
                             (star, battle_id, side, pos))
                changed += 1
            column = totals.get(side)
            if column:
                conn.execute("UPDATE battles_v2 SET %s=? WHERE battle_id=?" % column,
                             (new_total, battle_id))
        conn.commit()
        print("updated %d hero rows" % changed)
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
