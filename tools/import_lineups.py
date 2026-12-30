"""Import the purchased query service's lineups into the server database.

`tools/fetch_lineups.py` writes `data/lineups/<server>/all-teams.json`; this turns it into rows the
app can read. The vendor's shape is much richer than anything our own battles produce - hero country,
troop kind, two tactics per hero, treasure, exchange ratio, merit - so it gets its own table instead
of being squeezed into the snapshot built from battle reports.

Idempotent: a row is keyed by (server, team_ref) when the vendor supplies one, else by
(server, player, hero ids), so re-importing an updated file refreshes rather than duplicates.

    py tools\\import_lineups.py --file data\\lineups\\X6271\\all-teams.json --dry-run
    py tools\\import_lineups.py --file data\\lineups\\X6271\\all-teams.json
"""

import argparse
import json
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    from stzb_server import config  # noqa: E402
    DEFAULT_DB = str(config.DB_PATH)
except Exception:  # run from /tmp on the server, where the package is not importable by name
    DEFAULT_DB = os.path.join(ROOT, "data", "stzb_server.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendor_teams (
    server        TEXT NOT NULL,
    player        TEXT NOT NULL,
    alliance      TEXT,
    team_key      TEXT NOT NULL,
    -- one column group per hero slot: 大营 / 中军 / 前锋
    main_id       INTEGER, main_name TEXT, main_level INTEGER, main_red INTEGER,
    main_troop    INTEGER, main_country TEXT, main_tactic TEXT, main_treasure TEXT,
    middle_id     INTEGER, middle_name TEXT, middle_level INTEGER, middle_red INTEGER,
    middle_troop  INTEGER, middle_country TEXT, middle_tactic TEXT, middle_treasure TEXT,
    front_id      INTEGER, front_name TEXT, front_level INTEGER, front_red INTEGER,
    front_troop   INTEGER, front_country TEXT, front_tactic TEXT, front_treasure TEXT,
    team_red      INTEGER,
    completeness  TEXT,
    tactic_level  REAL,
    battles       INTEGER,
    kills         INTEGER,
    losses        INTEGER,
    merit         INTEGER,
    exchange      REAL,
    sparta_ratio  REAL,
    last_seen     INTEGER,
    data_version  TEXT,
    fetched_at    INTEGER,
    PRIMARY KEY (server, team_key)
);
CREATE INDEX IF NOT EXISTS idx_vendor_player ON vendor_teams(server, player);
CREATE INDEX IF NOT EXISTS idx_vendor_exchange ON vendor_teams(server, exchange);
"""


def split_general(text):
    """"5★-魏-弓-XP曹彰" -> ("XP曹彰", "魏", 1). Troop comes from the caller's numeric field."""
    raw = str(text or "").strip()
    if not raw:
        return "", "", 0
    parts = raw.split("-")
    if len(parts) < 4:
        return raw, "", 0
    name = "-".join(parts[3:]).strip()
    country = parts[1].strip()
    return name, country, 0


def troop_code(numeric, branch):
    """The vendor's troop_type packs base+advance, e.g. 23 = 骑; the units digit is the kind.

    1 弓 / 2 步 / 3 骑, the same convention as our own `army_hero_type` codes.
    """
    try:
        code = int(numeric) % 10
        if code in (1, 2, 3):
            return code
    except (TypeError, ValueError):
        pass
    return {"弓": 1, "步": 2, "骑": 3}.get(str(branch or "").strip(), 0)


def treasure_text(value):
    if not isinstance(value, dict):
        return ""
    name = str(value.get("name") or "").strip()
    if not name or name == "未装备":
        return ""
    feature = value.get("feature") or {}
    feature_name = str(feature.get("name") or "").strip() if isinstance(feature, dict) else ""
    effect = str(feature.get("effect_value") or "").strip() if isinstance(feature, dict) else ""
    suffix = "".join(part for part in (feature_name, effect) if part)
    return "%s(%s)" % (name, suffix) if suffix else name


def rows_from(team, server, version, fetched_at):
    main_name, main_country, _ = split_general(team.get("main_general"))
    middle_name, middle_country, _ = split_general(team.get("middle_general"))
    front_name, front_country, _ = split_general(team.get("front_general"))
    team_key = str(team.get("team_ref") or "").strip()
    if not team_key:
        team_key = "%s|%s|%s|%s" % (team.get("player_name"), team.get("main_id"),
                                    team.get("middle_id"), team.get("front_id"))
    return (
        server, str(team.get("player_name") or ""), str(team.get("alliance_name") or ""), team_key,
        team.get("main_id"), main_name, team.get("main_level"), team.get("main_redness"),
        troop_code(team.get("main_troop_type"), team.get("main_troop_branch")), main_country, str(team.get("main_tactics") or ""),
        treasure_text(team.get("main_treasure")),
        team.get("middle_id"), middle_name, team.get("middle_level"), team.get("middle_redness"),
        troop_code(team.get("middle_troop_type"), team.get("middle_troop_branch")), middle_country, str(team.get("middle_tactics") or ""),
        treasure_text(team.get("middle_treasure")),
        team.get("front_id"), front_name, team.get("front_level"), team.get("front_redness"),
        troop_code(team.get("front_troop_type"), team.get("front_troop_branch")), front_country, str(team.get("front_tactics") or ""),
        treasure_text(team.get("front_treasure")),
        team.get("team_redness"), str(team.get("team_completeness") or ""),
        team.get("avg_tactic_level"), team.get("battle_count"), team.get("total_kills"),
        team.get("total_losses"), team.get("estimated_merit"), team.get("exchange_ratio"),
        team.get("player_sparta_ratio_value"), team.get("last_seen"), version, fetched_at,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", required=True)
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not os.path.isfile(args.file):
        raise SystemExit("no such file: %s" % args.file)
    with open(args.file, encoding="utf-8") as handle:
        document = json.load(handle)
    teams = document.get("teams") or []
    server = str(document.get("server_name") or "unknown")
    version = str(document.get("data_version") or document.get("fetched_at") or "")
    fetched_at = int(document.get("fetched_at") or time.time())
    print("file     :", args.file)
    print("server   :", server, "| teams:", len(teams))
    if not teams:
        raise SystemExit("nothing to import")

    placeholders = ",".join("?" * 40)
    payload = [rows_from(team, server, version, fetched_at) for team in teams]

    if args.dry_run:
        print("dry run  : would upsert %d rows into %s" % (len(payload), args.db))
        print("sample   :", payload[0][:8])
        return 0

    conn = sqlite3.connect(args.db, timeout=60)
    try:
        conn.executescript(SCHEMA)
        with conn:
            conn.executemany(
                "INSERT INTO vendor_teams VALUES (%s) ON CONFLICT(server, team_key) DO UPDATE SET "
                "player=excluded.player, alliance=excluded.alliance, main_id=excluded.main_id, "
                "main_name=excluded.main_name, main_level=excluded.main_level, "
                "main_red=excluded.main_red, main_troop=excluded.main_troop, "
                "main_country=excluded.main_country, main_tactic=excluded.main_tactic, "
                "main_treasure=excluded.main_treasure, middle_id=excluded.middle_id, "
                "middle_name=excluded.middle_name, middle_level=excluded.middle_level, "
                "middle_red=excluded.middle_red, middle_troop=excluded.middle_troop, "
                "middle_country=excluded.middle_country, middle_tactic=excluded.middle_tactic, "
                "middle_treasure=excluded.middle_treasure, front_id=excluded.front_id, "
                "front_name=excluded.front_name, front_level=excluded.front_level, "
                "front_red=excluded.front_red, front_troop=excluded.front_troop, "
                "front_country=excluded.front_country, front_tactic=excluded.front_tactic, "
                "front_treasure=excluded.front_treasure, team_red=excluded.team_red, "
                "completeness=excluded.completeness, tactic_level=excluded.tactic_level, "
                "battles=excluded.battles, kills=excluded.kills, losses=excluded.losses, "
                "merit=excluded.merit, exchange=excluded.exchange, "
                "sparta_ratio=excluded.sparta_ratio, last_seen=excluded.last_seen, "
                "data_version=excluded.data_version, fetched_at=excluded.fetched_at"
                % placeholders,
                payload,
            )
        total = conn.execute("SELECT COUNT(*) FROM vendor_teams WHERE server=?", (server,)).fetchone()[0]
        players = conn.execute(
            "SELECT COUNT(DISTINCT player) FROM vendor_teams WHERE server=?", (server,)).fetchone()[0]
    finally:
        conn.close()
    print("imported :", len(payload), "rows")
    print("in db    :", total, "teams /", players, "players for", server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
