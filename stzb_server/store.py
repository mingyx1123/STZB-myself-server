"""Server-side SQLite storage: schema bootstrap and battle upserts.

The schema is exported from a fully migrated stzb_watcher database so the column set matches
what `upsert_battle_0a` writes. `upsert_battle_0a` inserts only into columns that exist, so a
missing column drops data silently — `ensure_schema` therefore verifies the critical ones and
fails loudly instead.
"""

import re
import sqlite3
import time
from pathlib import Path

from . import config
from . import parser

_schema_sql = None

# Columns the aggregation layer reads. If any is missing the exported schema is wrong.
REQUIRED_BATTLES_V2 = (
    "battle_id", "time", "result", "atk_name", "def_name", "atk_union", "def_union",
    "all_skill_info", "atk_advance", "def_advance", "is_npc", "wid_name",
)

EXTRA_COLUMNS = (
    ("battles_v2", "season", "TEXT"),
    ("battles_v2", "profile_id", "TEXT"),
    ("battle_heroes", "star", "INTEGER DEFAULT 0"),
)

# Battles captured before season labelling existed. They keep their own bucket instead of being
# folded into whichever season happens to be current.
UNKNOWN_SEASON = "unlabelled"


def connect(db_path=None):
    path = Path(db_path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def _columns(conn, table):
    return {row[1] for row in conn.execute("PRAGMA table_info(%s)" % table)}


def _schema():
    global _schema_sql
    if _schema_sql is None:
        text = config.SCHEMA_PATH.read_text(encoding="utf-8")
        text = re.sub(r"(?i)\bcreate\s+table\s+(?!if\s+not\s+exists)", "CREATE TABLE IF NOT EXISTS ", text)
        text = re.sub(r"(?i)\bcreate\s+unique\s+index\s+(?!if\s+not\s+exists)",
                      "CREATE UNIQUE INDEX IF NOT EXISTS ", text)
        text = re.sub(r"(?i)\bcreate\s+index\s+(?!if\s+not\s+exists)", "CREATE INDEX IF NOT EXISTS ", text)
        _schema_sql = text
    return _schema_sql


def ensure_schema(conn):
    conn.executescript(_schema())
    for table, column, declaration in EXTRA_COLUMNS:
        if column not in _columns(conn, table):
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, declaration))
    # Season-scoped reads are the default path, so the column needs an index of its own; the
    # primary key stays battle_id, which the game keeps unique inside one world+season.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_bv2_season_time ON battles_v2(season, time)")
    # Evidence for the one question the army-id index depends on: does the Android client's battle body
    # carry an army id at all? PC-channel bodies carry `attack_idu`; every `source_file='android'` row
    # seen so far has none, so the raw battle object is kept (bounded, newest 30) until we know which
    # field to read. This is small on purpose: it is a probe, not an archive.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS battle_field_samples("
        "battle_id INTEGER PRIMARY KEY, msg_id INTEGER, source TEXT, season TEXT, "
        "saved_at INTEGER NOT NULL, payload TEXT NOT NULL)")
    # One-time normalisation: rows written before this change carry '' and would otherwise form a
    # third bucket that no query asks for.
    conn.execute("UPDATE battles_v2 SET season=? WHERE season IS NULL OR season=''", (UNKNOWN_SEASON,))
    conn.commit()
    missing = [name for name in REQUIRED_BATTLES_V2 if name not in _columns(conn, "battles_v2")]
    if missing:
        raise RuntimeError(
            "battles_v2 is missing %s; schema.sql was exported from an incomplete database" % (missing,))
    return conn


def open_database(db_path=None):
    conn = connect(db_path)
    ensure_schema(conn)
    return conn


def upsert_battle(conn, record, season="", profile_id=""):
    """Write one parsed battle. Returns True when it was new (battle_id is the global key)."""
    inserted = parser.upsert_battle(conn, record)
    if inserted:
        conn.execute(
            "UPDATE battles_v2 SET season=?, profile_id=? WHERE battle_id=?",
            ((season or "").strip() or UNKNOWN_SEASON, profile_id, record.get("battle_id", 0)),
        )
    return inserted


def save_battle_sample(conn, record, msg_id, source, season, payload_text):
    """Keep one raw battle body for a battle whose army ids could not be read.

    The question this answers: the PC channel's battle object carries `attack_idu`, but every battle
    uploaded by the Android client lands with `atk_team_id = 0` — so the army id the overlay needs is
    either under another field name or absent from the phone's body. Keeping the raw object (bounded,
    newest 30) is how we find out without asking anyone to re-capture by hand.
    """
    battle_id = int(record.get("battle_id") or 0)
    if battle_id <= 0 or not payload_text:
        return
    conn.execute(
        "INSERT OR REPLACE INTO battle_field_samples(battle_id,msg_id,source,season,saved_at,payload) "
        "VALUES(?,?,?,?,?,?)",
        (battle_id, int(msg_id or 0), str(source or "")[:80], str(season or "")[:32],
         int(time.time()), payload_text[:4000]))
    conn.execute(
        "DELETE FROM battle_field_samples WHERE battle_id NOT IN "
        "(SELECT battle_id FROM battle_field_samples ORDER BY saved_at DESC LIMIT 30)")


def latest_season(conn):
    """The season of the newest battle, or the unlabelled bucket when the table is empty.

    Used as the default for every aggregate: an uploader that forgets to pass a season would
    otherwise quietly mix new battles into whatever query asked for.
    """
    row = conn.execute(
        "SELECT COALESCE(season, ?) FROM battles_v2 ORDER BY time DESC LIMIT 1",
        (UNKNOWN_SEASON,)).fetchone()
    return row[0] if row else UNKNOWN_SEASON


def battle_rows(conn, season=None, include_npc=False, newest_first=True, limit=None):
    sql = ("SELECT battle_id, time, result, atk_name, def_name, atk_union, def_union, "
           "all_skill_info, atk_advance, def_advance, atk_hero_type, def_hero_type, "
           "atk_gear_info, def_gear_info, wid_name, fight_type "
           "FROM battles_v2")
    where, params = [], []
    if not include_npc:
        where.append("COALESCE(is_npc,0)=0")
    if season is not None:
        # Strict equality: an empty season is its own bucket instead of leaking into every season.
        where.append("COALESCE(season,'')=?")
        params.append(season)
    if where:
        sql += " WHERE " + " AND ".join(where)
    # Without an ORDER BY sqlite returns insertion order, i.e. oldest first - which is why the web
    # page looked like it only had old data: it was showing the 50 oldest battles of the run.
    sql += " ORDER BY time DESC" if newest_first else " ORDER BY time ASC"
    if limit:
        sql += " LIMIT ?"
        params.append(int(limit))
    return conn.execute(sql, params).fetchall()


def hero_rows(conn, season=None, include_npc=False):
    """{battle_id: {'atk': [...], 'def': [...]}} in position order, with 红度 (star)."""
    ids = [row["battle_id"] for row in battle_rows(conn, season, include_npc)]
    result = {}
    if not ids:
        return result
    for chunk_start in range(0, len(ids), 900):
        chunk = ids[chunk_start:chunk_start + 900]
        placeholders = ",".join("?" * len(chunk))
        for row in conn.execute(
                "SELECT battle_id, side, pos, hero_id, hero_name, level, star FROM battle_heroes "
                "WHERE battle_id IN (%s) ORDER BY battle_id, side, pos" % placeholders, chunk):
            side = result.setdefault(row["battle_id"], {}).setdefault(row["side"], [])
            side.append({
                "id": row["hero_id"], "name": row["hero_name"],
                "level": row["level"] or 0, "star": row["star"] or 0,
            })
    return result


MAX_LINEUP_IDS = 50


def army_lineups(conn, season, army_ids):
    """{army_id (str): newest battle lineup} for the army ids the client is looking at right now.

    This is the server half of the reference client's `army_report_index` lookup
    (`enemy_store.go:137-176`, `matchArmies`): an army drawn on the map is identified by its physical
    army id, and the only place that says which heroes it fields is a battle report whose `attack_idu`
    / `defend_idu` starts with that same id. We do not need a separate index table because
    `battles_v2.atk_team_id` / `def_team_id` are already derived from those fields at ingest time
    (`parser/fields.py:extract_team_id`), so this is a plain query with a season filter.

    Season is **strict equality**, like every other aggregate here: an army belongs to the season it was
    fought in, and mixing seasons is how a lookup silently returns a different player's team.
    """
    wanted = []
    for value in army_ids or ():
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in wanted:
            wanted.append(number)
    wanted = wanted[:MAX_LINEUP_IDS]
    if not wanted:
        return {}
    marks = ",".join("?" * len(wanted))
    sql = (
        "SELECT atk_team_id AS army_id, battle_id, time, 'atk' AS side, atk_name AS player, "
        "atk_union AS union_name, atk_hero_type AS hero_type, atk_hp AS troops, all_skill_info "
        "FROM battles_v2 WHERE COALESCE(season,'')=? AND atk_team_id IN (%s) "
        "UNION ALL "
        "SELECT def_team_id, battle_id, time, 'def', def_name, def_union, def_hero_type, "
        "def_hp, all_skill_info "
        "FROM battles_v2 WHERE COALESCE(season,'')=? AND def_team_id IN (%s)"
    ) % (marks, marks)
    newest = {}
    for row in conn.execute(sql, [season, *wanted, season, *wanted]):
        army_id = row["army_id"]
        if army_id <= 0:
            continue
        previous = newest.get(army_id)
        if previous is None or (row["time"] or 0, row["battle_id"]) > (previous["time"] or 0, previous["battle_id"]):
            newest[army_id] = dict(row)
    if not newest:
        return {}
    battle_ids = sorted({row["battle_id"] for row in newest.values()})
    heroes = {}
    for chunk_start in range(0, len(battle_ids), 500):
        chunk = battle_ids[chunk_start:chunk_start + 500]
        placeholders = ",".join("?" * len(chunk))
        for row in conn.execute(
                "SELECT battle_id, side, pos, hero_id, hero_name, level, star FROM battle_heroes "
                "WHERE battle_id IN (%s) ORDER BY battle_id, side, pos" % placeholders, chunk):
            heroes.setdefault((row["battle_id"], row["side"]), []).append({
                "id": row["hero_id"], "name": row["hero_name"],
                "level": row["level"] or 0, "star": row["star"] or 0,
            })
    items = {}
    for army_id, row in newest.items():
        items[str(army_id)] = {
            "battleId": row["battle_id"],
            "time": row["time"] or 0,
            "side": row["side"],
            "player": row["player"] or "",
            "union": row["union_name"] or "",
            "heroType": row["hero_type"] or "",
            "troops": row["troops"] or 0,
            "heroes": heroes.get((row["battle_id"], row["side"]), []),
        }
    return items
