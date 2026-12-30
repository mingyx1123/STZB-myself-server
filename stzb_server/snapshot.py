"""Snapshot building: the compact payload the phone keeps, and the counter matrix for the web."""

import collections
import time

from . import config
from . import lineup
from . import skills
from . import store


def resolve_season(conn, season=None):
    """Blank or missing season means "whatever the newest battle belongs to"."""
    if season:
        return season
    return store.latest_season(conn)


def mobile_snapshot(conn, season=None, teams_per_player=None):
    """Everything the phone needs for a battle decision, in one small document.

    Measured at ~107 KB for 3,800 battles / 641 players, so a client can simply pull it whole a
    few times a day and replace its local copy.
    """
    limit = teams_per_player or config.MOBILE_TEAMS_PER_PLAYER
    season = resolve_season(conn, season)
    players = lineup.build(conn, season, main_only=True)
    compact = {}
    for name, info in players.items():
        teams = []
        main_teams = sorted(
            (team for team in info["teams"] if team.get("isMain")),
            key=lambda team: -int(team.get("lastUse") or 0),
        )
        for team in main_teams:
            teams.append({
                "identityKey": team.get("identityKey", ""),
                "familyKey": team.get("familyKey", ""),
                "heroes": team["heroes"],
                "skills": [[slot["name"] for slot in hero_slots] for hero_slots in team["skills"]],
                "equipment": team.get("equipment", []),
                "history": [
                    {
                        "skills": [[slot["name"] for slot in hero_slots]
                                   for hero_slots in version.get("skills", [])],
                        "equipment": version.get("equipment", []),
                        "lastUse": version.get("lastUse", 0),
                        "games": version.get("games", 0),
                    }
                    for version in team.get("history", [])
                ],
                "red": team["red"],
                "avgLevel": team["avgLevel"],
                "games": team["games"],
                "lastUse": team.get("lastUse", 0),
                "isMain": bool(team.get("isMain")),
                # Canonical troop kinds remain for backwards compatibility; matching uses the
                # order-independent bow,foot,cavalry count signature.
                "heroTypes": team.get("heroTypes", ""),
                "troopSignature": team.get("troopSignature", ""),
                "win": team["win"], "draw": team["draw"], "lose": team["lose"],
                "winRate": team["winRate"],
                "complete": len(team["heroes"]) >= 3,
            })
        if not teams:
            continue
        compact[name] = {"union": info["union"], "lastSeen": info["lastSeen"], "teams": teams}
    return {
        "ok": True,
        "generatedAt": int(time.time()),
        "season": season or "",
        "playerCount": len(compact),
        "players": compact,
    }


def counter_matrix(conn, season=None, min_games=None):
    """Lineup-vs-lineup win rates including skills, attacker/defender agnostic, self-play removed.

    Mirrors the local tool's 克制分析: the pair is unordered, a lineup key includes the three
    heroes plus the skills each learned, and the report is oriented as strong vs weak.
    """
    threshold = min_games or config.COUNTER_MIN_GAMES
    season = resolve_season(conn, season)
    pairs = collections.defaultdict(lambda: {"a": 0, "b": 0, "draw": 0, "total": 0,
                                             "aDisp": None, "bDisp": None})

    heroes_by_battle = store.hero_rows(conn, season)
    counted = 0
    for battle in store.battle_rows(conn, season):
        sides = heroes_by_battle.get(battle["battle_id"]) or {}
        attacker = sides.get("atk") or []
        defender = sides.get("def") or []
        if len(attacker) < 3 or len(defender) < 3:
            continue
        atk_slots, def_slots = skills.split_sides(battle["all_skill_info"])
        if not atk_slots or not def_slots:
            continue
        if not all(len(slot) >= 1 for slot in atk_slots) or not all(len(slot) >= 1 for slot in def_slots):
            continue
        atk_key, atk_display = _compose(attacker[:3], atk_slots)
        def_key, def_display = _compose(defender[:3], def_slots)
        if atk_key == def_key:
            continue
        pair = tuple(sorted((atk_key, def_key)))
        entry = pairs[pair]
        entry["total"] += 1
        if entry["aDisp"] is None:
            entry["aDisp"], entry["bDisp"] = (atk_display, def_display) if pair[0] == atk_key \
                else (def_display, atk_display)
        from . import results
        verdict = results.outcome("atk", battle["result"])
        if verdict == results.WIN:
            entry["a" if pair[0] == atk_key else "b"] += 1
        elif verdict == results.LOSE:
            entry["b" if pair[0] == atk_key else "a"] += 1
        else:
            entry["draw"] += 1
        counted += 1

    rows = []
    for (_, _), entry in pairs.items():
        if entry["total"] < threshold:
            continue
        a_rate = entry["a"] / entry["total"] * 100
        b_rate = entry["b"] / entry["total"] * 100
        strong, weak = entry["aDisp"], entry["bDisp"]
        strong_wins, weak_wins = entry["a"], entry["b"]
        if b_rate > a_rate:
            strong, weak = weak, strong
            strong_wins, weak_wins = weak_wins, strong_wins
            a_rate, b_rate = b_rate, a_rate
        rows.append({
            "total": entry["total"], "win": strong_wins, "lose": weak_wins,
            "draw": entry["draw"], "rate": round(a_rate, 1),
            "strong": strong, "weak": weak,
        })
    rows.sort(key=lambda row: -row["total"])
    return {"ok": True, "season": season or "", "countedBattles": counted, "pairs": rows}


def _compose(heroes, slots):
    parts, display = [], []
    for index, hero in enumerate(heroes):
        learned = [slot["name"] for slot in slots[index]] if index < len(slots) else []
        parts.append("%s(%s)" % (hero["name"], "/".join(sorted(learned))))
        display.append({"hero": hero["name"], "skills": learned})
    return " | ".join(sorted(parts)), display
