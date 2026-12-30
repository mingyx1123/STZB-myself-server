"""Lineup aggregation, ported from the local tool's semantics.

Three pieces the local tool got right and that are easy to lose:

1. **Partial reports** (残局): a report can list only two of a team's three heroes. The fuller
   record wins; the partial one only adds to the game count.
2. **Hero conflict resolution**: one hero cannot stand in two armies, so a player's team list
   is filtered newest-first, dropping any team that reuses an already-claimed hero.
3. **Per-team win/draw/loss**, counted only for complete (three-hero) appearances.

Result semantics come from `results.py` (stzb_watcher's mapping), not the local tool's older one.
"""

import collections

from . import results
from . import skills
from . import store
from .parser.names import canonical_hero_id, gear_feature, gear_identity, hero_identity


def _team_key(heroes):
    """Exact concrete-card identity in 大营/中军/前锋 order."""
    return ",".join(str(h["id"]) for h in heroes)


def _family_key(heroes):
    """Configured identity-family key in 大营/中军/前锋 order."""
    return ",".join(str(canonical_hero_id(h["id"])) for h in heroes)


def _version_key(slots, equipment):
    skill_key = "|".join(
        ",".join(str(skill.get("id") or 0) for skill in slot) for slot in (slots or [])[:3]
    )
    equipment_key = "|".join(
        "%s,%s,%s" % (
            item.get("gearId", 0), item.get("level", 0), item.get("featureId", 0),
        )
        for item in (equipment or [])[:3]
    )
    return skill_key + ";" + equipment_key


def _parse_equipment(text, hero_count, defense=False):
    """Battle gear string -> hero-position equipment, tolerating both observed placeholder layouts."""
    rows = []
    for chunk in str(text or "").split(";"):
        values = []
        for value in chunk.split(",")[:3]:
            try:
                values.append(int(value.strip() or 0))
            except (TypeError, ValueError):
                values.append(0)
        if values:
            rows.append((values + [0, 0, 0])[:3])
    count = min(max(int(hero_count or 0), 0), 3)
    if not rows or count == 0:
        return []
    first = rows[:count]
    shifted = rows[1:1 + count]
    preferred, alternate = (first, shifted) if defense else (shifted, first)
    if sum(1 for row in alternate if row[0] > 0) > sum(1 for row in preferred if row[0] > 0):
        preferred = alternate
    while len(preferred) < count:
        preferred.append([0, 0, 0])
    output = []
    for gear_id, level, feature_id in preferred:
        gear = gear_identity(gear_id)
        feature = gear_feature(feature_id)
        output.append({
            "gearId": gear_id,
            "name": str(gear.get("name") or ""),
            "level": level,
            "featureId": feature_id,
            "featureName": str(feature.get("name") or ""),
            "featureLevel": int(feature.get("level") or 0),
        })
    return output


def _observe_skill_version(record, slots, equipment, when, hero_count):
    if not skills.is_main(hero_count, slots):
        return
    key = _version_key(slots, equipment)
    version = record["skillVersions"].get(key)
    if version is None:
        version = record["skillVersions"][key] = {
            "key": key,
            "skills": [list(slot) for slot in slots[:3]],
            "equipment": [dict(item) for item in equipment[:3]],
            "lastUse": when,
            "games": 0,
        }
    version["games"] += 1
    version["lastUse"] = max(int(version["lastUse"] or 0), int(when or 0))


def _red(heroes):
    return sum(int(h.get("star") or 0) for h in heroes)


def _avg_level(heroes):
    return round(sum(int(h.get("level") or 0) for h in heroes) / len(heroes), 1) if heroes else 0.0


def _troop_signature(hero_types):
    """Order-independent `bow,foot,cavalry` counts, or empty when no kind is known."""
    kinds = [int(value) for value in str(hero_types or "") if value in "123"]
    if not kinds:
        return ""
    return ",".join(str(kinds.count(kind)) for kind in (1, 2, 3))


def build(conn, season=None, include_npc=False, main_only=False):
    """Aggregate a player's teams; `main_only` filters before hero-conflict resolution."""
    heroes_by_battle = store.hero_rows(conn, season, include_npc)
    teams = collections.defaultdict(dict)     # player -> key -> team record
    stats = collections.defaultdict(collections.Counter)  # (player, key) -> win/draw/lose
    unions = {}
    last_seen = {}

    for battle in store.battle_rows(conn, season, include_npc):
        battle_id = battle["battle_id"]
        sides = heroes_by_battle.get(battle_id) or {}
        for side, name, union in (
                ("atk", battle["atk_name"], battle["atk_union"]),
                ("def", battle["def_name"], battle["def_union"])):
            if not name:
                continue
            heroes = sides.get(side) or []
            if not heroes:
                continue
            key = _team_key(heroes)
            bucket = teams[name]
            record = bucket.get(key)
            when = battle["time"] or 0
            attacker_slots, defender_slots = skills.split_sides(battle["all_skill_info"])
            candidate_slots = (attacker_slots if side == "atk" else defender_slots) or []
            candidate_hero_type = _hero_kinds(
                battle["atk_hero_type" if side == "atk" else "def_hero_type"], side == "def")
            candidate_equipment = _parse_equipment(
                battle["atk_gear_info" if side == "atk" else "def_gear_info"],
                len(heroes),
                side == "def",
            )
            if record is None:
                record = bucket[key] = {
                    "heroes": [dict(h) for h in heroes],
                    "skills": candidate_slots,
                    "skillVersions": {},
                    "heroType": candidate_hero_type,
                    "games": 0,
                    "lastUse": when,
                    "complete": len(heroes) >= 3,
                }
            else:
                record["skills"] = skills.merge_slots(record.get("skills"), candidate_slots)
                if not record.get("heroType"):
                    record["heroType"] = candidate_hero_type
                if len(heroes) > len(record["heroes"]):
                    record["heroes"] = [dict(h) for h in heroes]
                    record["complete"] = len(heroes) >= 3
                for position, hero in enumerate(heroes):
                    if position < len(record["heroes"]):
                        kept = record["heroes"][position]
                        if hero["level"] > kept["level"]:
                            kept["level"] = hero["level"]
                        if hero["star"] > kept["star"]:
                            kept["star"] = hero["star"]
                record["lastUse"] = max(record["lastUse"], when)
            _observe_skill_version(record, candidate_slots, candidate_equipment, when, len(heroes))
            record["games"] += 1
            if len(heroes) >= 3:
                stats[(name, key)][results.outcome(side, battle["result"])] += 1
            unions.setdefault(name, union or "")
            last_seen[name] = max(last_seen.get(name, 0), when)

    output = {}
    for player, bucket in teams.items():
        merged = _merge_partials(bucket)
        for team in merged:
            versions = sorted(
                team.get("skillVersions", {}).values(),
                key=lambda version: -int(version.get("lastUse") or 0),
            )
            team["skillVersionsSorted"] = versions
            team["isMain"] = len(team["heroes"]) == 3 and bool(versions)
            if versions:
                team["skills"] = versions[0]["skills"]
                team["equipment"] = versions[0].get("equipment", [])
                team["mainLastUse"] = versions[0]["lastUse"]
            else:
                team["equipment"] = []
                team["mainLastUse"] = 0
        if main_only:
            # Matching candidates must preserve every historical main lineup. A newer lineup that shares a
            # hero is not evidence that the older one never existed; same-signature candidates are shown
            # together on the phone and ordered by lastUse.
            resolved = sorted(
                (team for team in merged if team["isMain"]),
                key=lambda team: -int(team.get("mainLastUse") or 0),
            )
        else:
            resolved = _resolve_conflicts(merged)
            resolved.sort(key=lambda team: (-_avg_level(team["heroes"]), -_red(team["heroes"])))
        prepared = []
        for team in resolved:
            counts = stats.get((player, team["key"]), collections.Counter())
            win, draw, lose = counts[results.WIN], counts[results.DRAW], counts[results.LOSE]
            decided = win + draw + lose
            prepared_heroes = []
            for hero in team["heroes"]:
                identity = hero_identity(hero["id"])
                prepared_heroes.append({
                    "id": hero["id"],
                    "canonicalId": int(identity.get("canonicalId") or hero["id"]),
                    "variantKind": identity.get("variantKind") or "UNKNOWN",
                    "country": identity.get("country") or "",
                    "troopType": int(identity.get("troopType") or 0),
                    "name": hero["name"], "level": hero["level"], "star": hero["star"],
                })
            versions = team.get("skillVersionsSorted", [])
            prepared.append({
                "identityKey": team["key"],
                "familyKey": _family_key(team["heroes"]),
                "heroes": prepared_heroes,
                "skills": team["skills"],
                "equipment": team.get("equipment", []),
                "red": _red(team["heroes"]),
                "avgLevel": _avg_level(team["heroes"]),
                "games": team["games"],
                "lastUse": team.get("mainLastUse", team["lastUse"]),
                "history": [
                    {
                        "skills": version["skills"],
                        "equipment": version.get("equipment", []),
                        "lastUse": version["lastUse"],
                        "games": version["games"],
                    }
                    for version in versions[1:]
                ],
                "isMain": team.get("isMain", False),
                "heroTypes": team.get("heroType", ""),
                "troopSignature": _troop_signature(team.get("heroType", "")),
                "win": win, "draw": draw, "lose": lose,
                "winRate": round(win / decided * 100, 1) if decided else None,
            })
        output[player] = {
            "union": unions.get(player, ""),
            "lastSeen": last_seen.get(player, 0),
            "teams": prepared,
        }
    return output


def _merge_partials(bucket):
    """Fold a two-hero subset into the three-hero record it belongs to (count only)."""
    ordered = sorted(bucket.items(), key=lambda kv: -len(kv[1]["heroes"]))
    merged = []
    for key, record in ordered:
        ids = set(key.split(","))
        target = next((m for m in merged if ids <= m["ids"]), None)
        if target is not None:
            target["games"] += record["games"]
            target["lastUse"] = max(target["lastUse"], record["lastUse"])
            continue
        merged.append({
            "ids": ids, "key": key, "heroes": record["heroes"], "skills": record["skills"],
            "skillVersions": record.get("skillVersions", {}),
            "heroType": record.get("heroType", ""),
            "games": record["games"], "lastUse": record["lastUse"], "complete": record["complete"],
        })
    return merged



def _hero_kinds(text, defense=False):
    """Battle hero-type string -> canonical per-hero troop kinds, e.g. "223" (1弓 2步 3骑).

    The attacker string pads an empty slot at the front, the defender at the back. A value's units
    digit is the troop kind (22 -> 2=步); a bare 1..3 is already a kind. Leading kinds stop at the
    first empty slot, so a two-hero team yields two digits. This is what the app compares against
    the army tuple's `army_hero_type` converted by `troopSlots()` (warroom: 兵种相符).
    """
    parts = []
    for chunk in str(text or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            parts.append(int(chunk))
        except ValueError:
            continue
    if not parts:
        return ""
    window = parts[:3] if defense else parts[1:4]
    kinds = []
    for value in window:
        unit = value % 10
        kind = unit if unit in (1, 2, 3) else (value if value in (1, 2, 3) else 0)
        if kind == 0:
            break
        kinds.append(str(kind))
    return "".join(kinds)


def _resolve_conflicts(merged):
    """Newest-first, drop any team that reuses a hero already claimed by a newer team."""
    selected, used = [], set()
    for team in sorted(merged, key=lambda t: -t["lastUse"]):
        if team["ids"] & used:
            continue
        selected.append(team)
        used |= team["ids"]
    return selected
