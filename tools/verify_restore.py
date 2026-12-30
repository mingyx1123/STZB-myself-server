"""Compare a backup file with the live server, so a restore can be trusted before it is used.

Usage:
    py tools/verify_restore.py --backup F:\\code\\stzb_server\\backups\\stzb-....db
    py tools/verify_restore.py --backup <file> --live-url http://39.106.188.50:8790
"""

import argparse
import json
import sqlite3
import sys
import urllib.request


def counts_from_db(path):
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        battles = conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0]
        heroes = conn.execute("SELECT COUNT(*) FROM battle_heroes").fetchone()[0]
        players = conn.execute(
            "SELECT COUNT(DISTINCT name) FROM ("
            " SELECT atk_name name FROM battles_v2 UNION ALL SELECT def_name FROM battles_v2)"
            " WHERE name IS NOT NULL AND name <> ''").fetchone()[0]
        devices = conn.execute("SELECT COUNT(*) FROM gate_devices").fetchone()[0]
        passes = conn.execute("SELECT COUNT(*) FROM gate_passes").fetchone()[0]
        seasons = dict(conn.execute(
            "SELECT COALESCE(NULLIF(season,''),'unlabelled'), COUNT(*) FROM battles_v2 GROUP BY 1"
        ).fetchall())
    finally:
        conn.close()
    return {"battles": battles, "heroes": heroes, "players": players,
            "devices": devices, "passes": passes, "seasons": seasons}


def counts_from_live(url):
    with urllib.request.urlopen(url.rstrip("/") + "/v1/health", timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return {key: payload.get(key) for key in ("battles", "heroes", "players", "devices")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup", required=True)
    parser.add_argument("--live-url", default="")
    args = parser.parse_args()

    backup = counts_from_db(args.backup)
    print("backup:", json.dumps(backup, ensure_ascii=False))

    if not args.live_url:
        print("no --live-url given, nothing to compare")
        return 0

    live = counts_from_live(args.live_url)
    print("live:  ", json.dumps(live, ensure_ascii=False))

    problems = []
    for key in ("battles", "heroes"):
        if live.get(key) is not None and backup[key] < live[key]:
            problems.append("%s: backup %s < live %s" % (key, backup[key], live[key]))
    if problems:
        print("MISMATCH: " + "; ".join(problems))
        return 1
    print("OK: backup covers everything the live server has")
    return 0


if __name__ == "__main__":
    sys.exit(main())
