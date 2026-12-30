"""Skill id -> display name, plus the slot parser for `all_skill_info`.

`all_skill_info` is one segment per hero that took part: `?, id1, lv1, id2, lv2, ...` separated
by ';'. Slots 0-2 are the attacker's 大营/中军/前锋 in order; slots 3-5 are the defender's and
have to be reversed (the client writes them the other way round).

Names come from `parser/data/skill_names.csv` — 6,572 ids, generated once by
`tools/build_parser_data.py` from the four sources this module used to read at runtime
(`skill_table.csv`, the battle-engine copy of it, `skills_full.json`, and the
`main_detail` -> `skill_detail_table` join). Reading one vendored file means the server no longer
depends on a stzb_watcher checkout to name a skill.
"""

import csv

from . import parser as parser_package


def names():
    """The whole table: {skill_id (str): name}."""
    return parser_package.skill_names()


def name(skill_id):
    if not skill_id:
        return ""
    return names().get(str(skill_id), "#%s" % skill_id)


def _row(fields, candidates):
    for candidate in candidates:
        if fields and candidate in fields:
            return candidate
    return None


def parse_slots(all_skill_info):
    """Return [ [{'id','level','name'}, ...], ... ] one list per hero slot in payload order."""
    slots = []
    for segment in str(all_skill_info or "").split(";"):
        fields = [part.strip() for part in segment.split(",")]
        if len(fields) < 3:
            continue
        learned = []
        index = 1
        while index < len(fields) - 1:
            raw_id, raw_level = fields[index], fields[index + 1]
            try:
                skill_id = int(raw_id)
                level = int(raw_level)
            except (TypeError, ValueError):
                skill_id = level = 0
            if skill_id:
                learned.append({"id": skill_id, "level": level, "name": name(skill_id)})
            index += 2
        slots.append(learned)
    return slots


def split_sides(all_skill_info):
    """(attacker_slots, defender_slots) or (None, None) when the payload is too short."""
    slots = parse_slots(all_skill_info)
    if len(slots) < 6:
        return None, None
    return slots[:3], list(reversed(slots[3:6]))


def merge_slots(kept, candidate):
    """Keep the more complete real skill list for each hero slot.

    Battle rows are newest-first. Equal-length slots therefore keep the newer observation, while an
    older but more complete row may fill a slot that the newest list packet only described partially.
    Whole slots are replaced; skills from different appearances are never unioned into an invented loadout.
    """
    kept = [list(slot) for slot in (kept or [])]
    candidate = candidate or []
    size = max(len(kept), len(candidate))
    while len(kept) < size:
        kept.append([])
    for index in range(size):
        incoming = candidate[index] if index < len(candidate) else []
        if len(incoming) > len(kept[index]):
            kept[index] = list(incoming)
    return kept


def is_main(hero_count, slots):
    """A main army has exactly three heroes and all three carry three non-empty skills."""
    if hero_count != 3 or not slots or len(slots) < 3:
        return False
    return all(len([skill for skill in slot if skill.get("id")]) >= 3 for slot in slots[:3])


def load_csv_names(path, id_keys=("skill_id", "id"), name_keys=("name",)):
    """Read `id,name` style CSV. Kept for tools that still import it; the parser does not need it."""
    table = {}
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames or []
            id_key = _row(fields, id_keys)
            name_key = _row(fields, name_keys)
            if not id_key or not name_key:
                return {}
            for row in reader:
                key = str(row.get(id_key) or "").strip()
                value = (row.get(name_key) or "").strip()
                if key and value:
                    table[key] = value
    except OSError:
        return {}
    return table
