"""Regenerate the parser's vendored name tables from a stzb_watcher checkout.

The server used to import the parser (and five data files, ~5 MB) out of the stzb_watcher directory
at runtime, which meant a deploy could not stand on its own. The parser is now in
`stzb_server/parser/`, and the only thing it still needs from the game are two name tables:

    parser/data/hero_names.csv    hero_id,name           (from hero_table.csv, 2077 heroes)
    parser/data/skill_names.csv   skill_id,name          (skill_table.csv + skills_full.json + join)

They are trimmed on purpose: `hero_table.csv` is 1.1 MB of columns, of which the parser wants two.
Rerun this after a client update; it refuses to silently lose coverage.

    py tools\\build_parser_data.py --dry-run
    py tools\\build_parser_data.py --watcher F:\\code\\stzb_watcher
"""

import argparse
import csv
import json
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DEFAULT_WATCHER = r"F:\code\stzb_watcher"
DATA_DIR = os.path.join(ROOT, "stzb_server", "parser", "data")
DEFAULT_DATASET = "client-9.2.2"
HERO_CATALOG_HEADER = (
    "hero_id", "name", "base_hero_id", "canonical_id", "icon_hero_id", "season_code",
    "is_season_card", "is_sp_card", "is_baijia_hero", "troop_type", "country", "quality",
    "variant_kind", "config_version",
)


def _int(row, key):
    try:
        return int(row.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def hero_catalog(watcher, dataset=DEFAULT_DATASET):
    """Runtime identity projection from the versioned client hero table."""
    path = os.path.join(watcher, "data", "intelligence", dataset, "hero_table.csv")
    rows = {}
    with open(path, encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            hero_id = _int(row, "heroid")
            if hero_id > 0:
                rows[hero_id] = row

    def canonical(hero_id):
        current, seen = hero_id, set()
        while current not in seen:
            seen.add(current)
            row = rows.get(current)
            base = _int(row or {}, "base_hero_id")
            if base <= 0 or base not in rows:
                return current
            current = base
        return hero_id

    catalog = {}
    for hero_id, row in rows.items():
        base = _int(row, "base_hero_id")
        season_card = _int(row, "is_season_card")
        sp_card = _int(row, "is_sp_card")
        baijia = _int(row, "is_baijia_hero")
        if baijia and base == 0:
            kind = "STORY_EXCLUSIVE"
        elif base > 0 and sp_card:
            kind = "SP_VARIANT"
        elif base > 0 and season_card:
            kind = "SEASON_VARIANT"
        elif base > 0:
            kind = "VARIANT"
        elif _int(row, "is_release"):
            kind = "BASE"
        else:
            kind = "INDEPENDENT"
        catalog[str(hero_id)] = {
            "hero_id": hero_id,
            "name": str(row.get("name") or "").strip(),
            "base_hero_id": base,
            "canonical_id": canonical(hero_id),
            "icon_hero_id": _int(row, "icon_hero_id") or hero_id,
            "season_code": _int(row, "season"),
            "is_season_card": season_card,
            "is_sp_card": sp_card,
            "is_baijia_hero": baijia,
            "troop_type": _int(row, "hero_type"),
            "country": str(row.get("country_name") or "").strip(),
            "quality": _int(row, "quality"),
            "variant_kind": kind,
            "config_version": dataset,
            "is_release": _int(row, "is_release"),
            "space_type": _int(row, "space_type"),
        }
    return catalog


def android_hero_config(catalog):
    troop_names = {1: "弓", 2: "步", 3: "骑"}
    output = {}
    for key, row in catalog.items():
        if not row["name"] or not row["is_release"] or row["space_type"] != 0:
            continue
        if row["quality"] not in (2, 3, 4, 5, 6) or row["troop_type"] not in troop_names:
            continue
        output[key] = {
            "iconId": row["icon_hero_id"],
            "type": troop_names[row["troop_type"]],
            "name": row["name"],
            "uniqueName": "%s-%s-%s" % (row["name"], row["country"], troop_names[row["troop_type"]]),
            "country": row["country"],
            "quality": row["quality"],
            "baseHeroId": row["base_hero_id"],
            "canonicalId": row["canonical_id"],
            "seasonCode": row["season_code"],
            "seasonCard": bool(row["is_season_card"]),
            "spCard": bool(row["is_sp_card"]),
            "baijiaHero": bool(row["is_baijia_hero"]),
            "variantKind": row["variant_kind"],
            "configVersion": row["config_version"],
        }
    return output


def _pick(fieldnames, candidates):
    for candidate in candidates:
        if fieldnames and candidate in fieldnames:
            return candidate
    return None


def hero_names(watcher):
    """(heroid, name) from the intelligence CSV - the table that covers 2077 heroes."""
    path = os.path.join(watcher, "data", "intelligence", "client-9.2.2", "hero_table.csv")
    table = {}
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        id_key = _pick(fields, ("heroid", "hero_id", "id"))
        name_key = _pick(fields, ("name",))
        if not id_key or not name_key:
            raise SystemExit("hero_table.csv has no id/name columns: %s" % (fields,))
        for row in reader:
            hero_id = str(row.get(id_key) or "").strip()
            name = (row.get(name_key) or "").strip()
            if hero_id and name:
                table[hero_id] = name
    # The scrape carries a few names the CSV lacks; it never wins over the CSV.
    scrape = os.path.join(watcher, "hero_scraper", "output", "heroes.json")
    try:
        with open(scrape, encoding="utf-8") as handle:
            for row in json.load(handle):
                hero_id = str(row.get("id") or "").strip()
                name = str(row.get("name") or "").strip()
                if hero_id and name:
                    table.setdefault(hero_id, name)
    except (OSError, ValueError, TypeError):
        pass
    return table


def skill_names(watcher):
    """The same merge order skills.py used at runtime, flattened into one table."""
    table = {}
    for path in (
        os.path.join(watcher, "data", "intelligence", "client-9.2.2", "skill_table.csv"),
        os.path.join(watcher, "battle-engine", "src", "main", "resources", "battle-config",
                     "skill_table.csv"),
    ):
        table.update(_skill_table(path))

    # hero_scraper/output/skills_full.json: list of {id, name}
    try:
        with open(os.path.join(watcher, "hero_scraper", "output", "skills_full.json"),
                  encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = []
    if isinstance(data, list):
        for row in data:
            if isinstance(row, dict):
                skill_id = row.get("id") or row.get("skill_id")
                name = row.get("name") or row.get("skill_name")
                if skill_id and name:
                    table.setdefault(str(skill_id), str(name))
    elif isinstance(data, dict):
        for skill_id, name in data.items():
            if isinstance(name, str):
                table.setdefault(str(skill_id), name)

    # Last resort: skill_table.main_detail -> skill_detail_table.detail_id -> effect name.
    details = {}
    try:
        with open(os.path.join(watcher, "data", "intelligence", "client-9.2.2",
                               "skill_detail_table.csv"), encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames or []
            id_key = _pick(fields, ("detail_id", "skill_detail_id", "id"))
            name_key = _pick(fields, ("name", "effect_name"))
            if id_key and name_key:
                for row in reader:
                    key = str(row.get(id_key) or "").strip()
                    value = (row.get(name_key) or "").strip()
                    if key and value:
                        details[key] = value
    except OSError:
        details = {}
    if details:
        for skill_id, detail in _skill_detail_links(watcher).items():
            if detail in details:
                table.setdefault(skill_id, details[detail])
    return table


def equipment_catalog(watcher, skills):
    """Small runtime projection of treasure names and report feature ids."""
    config_root = os.path.join(
        watcher, "battle-engine", "src", "main", "resources",
    )
    gear_path = os.path.join(config_root, "battle-config", "gear_id.json")
    with open(gear_path, encoding="utf-8") as handle:
        gear_rows = json.load(handle)
    gears = {}
    for row in gear_rows:
        try:
            gear_id = int(row.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if gear_id > 0:
            gears[str(gear_id)] = {
                "name": str(row.get("name") or "").strip(),
                "quality": str(row.get("quality") or "").strip(),
                "type": str(row.get("type") or "").strip(),
            }

    feature_path = os.path.join(config_root, "client-config", "tb_cfg_gear_feature.bin")
    with open(feature_path, "rb") as handle:
        data = handle.read()
    position = 0

    def read_int():
        nonlocal position
        value = struct.unpack_from("<i", data, position)[0]
        position += 4
        return value

    def read_string():
        nonlocal position
        length = read_int()
        if length == -1:
            return None
        if length == 0:
            return ""
        if length > 0:
            value = data[position:position + length * 2].decode("utf-16le")
            position += length * 2
            return value
        byte_count = ~length
        read_int()  # UTF-16 character count
        value = data[position:position + byte_count].decode("utf-8")
        position += byte_count
        return value

    string_table_length = read_int()
    string_table_end = position + string_table_length
    string_count = read_int()
    strings = [] if string_count < 0 else [read_string() for _ in range(string_count)]
    if position != string_table_end or data[position] != 2:
        raise SystemExit("invalid tb_cfg_gear_feature.bin string table")
    position += 1
    key_count = read_int()
    keys = [read_int() for _ in range(key_count)]
    if read_int() != key_count:
        raise SystemExit("invalid tb_cfg_gear_feature.bin row count")

    features = {}
    for _ in keys:
        if data[position] != 11:
            raise SystemExit("invalid tb_cfg_gear_feature.bin row")
        position += 1
        values = [read_int() for _ in range(11)]
        feature_id, feature_level, skill_index = values[0], values[2], values[8]
        skill_text = strings[skill_index] if 0 <= skill_index < len(strings) else ""
        skill_part = str(skill_text or "").split(";", 1)[0].split(",")
        try:
            skill_id = int(skill_part[0])
            skill_level = int(skill_part[1]) if len(skill_part) > 1 else feature_level
        except (TypeError, ValueError):
            skill_id, skill_level = 0, feature_level
        if feature_id > 0:
            features[str(feature_id)] = {
                "name": skills.get(str(skill_id), ""),
                "level": skill_level,
                "skillId": skill_id,
            }
    return {"gears": gears, "features": features}


def _skill_table(path):
    table = {}
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames or []
            id_key = _pick(fields, ("skill_id", "id"))
            name_key = _pick(fields, ("name",))
            if not id_key or not name_key:
                return {}
            for row in reader:
                skill_id = str(row.get(id_key) or "").strip()
                name = (row.get(name_key) or "").strip()
                if skill_id and name:
                    table[skill_id] = name
    except OSError:
        return {}
    return table


def _skill_detail_links(watcher):
    links = {}
    try:
        with open(os.path.join(watcher, "data", "intelligence", "client-9.2.2", "skill_table.csv"),
                  encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames or []
            id_key = _pick(fields, ("skill_id", "id"))
            detail_key = _pick(fields, ("main_detail", "detail_id"))
            if id_key and detail_key:
                for row in reader:
                    skill_id = str(row.get(id_key) or "").strip()
                    detail = str(row.get(detail_key) or "").strip()
                    if skill_id and detail:
                        links[skill_id] = detail
    except OSError:
        return {}
    return links


def _write(path, table, header):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for key in sorted(table, key=lambda value: (len(value), value)):
            writer.writerow([key, table[key]])
    os.replace(temporary, path)


def _write_catalog(path, catalog):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HERO_CATALOG_HEADER, extrasaction="ignore")
        writer.writeheader()
        for key in sorted(catalog, key=lambda value: (len(value), value)):
            writer.writerow(catalog[key])
    os.replace(temporary, path)


def _write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        handle.write("\n")
    os.replace(temporary, path)


def _existing_count(path):
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8", newline="") as handle:
        return max(0, sum(1 for _ in handle) - 1)


def _existing_json_count(path):
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
        return len(value) if isinstance(value, dict) else 0
    except (OSError, ValueError, TypeError):
        return 0


def _existing_equipment_count(path):
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
        return sum(len(value.get(key, {})) for key in ("gears", "features")) \
            if isinstance(value, dict) else 0
    except (OSError, ValueError, TypeError):
        return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--watcher", default=os.environ.get("STZB_WATCHER_DIR") or DEFAULT_WATCHER)
    parser.add_argument("--dataset-version", default=DEFAULT_DATASET)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not os.path.isdir(args.watcher):
        raise SystemExit("no such watcher checkout: %s" % args.watcher)

    catalog = hero_catalog(args.watcher, args.dataset_version)
    android_config = android_hero_config(catalog)
    skills = skill_names(args.watcher)
    equipment = equipment_catalog(args.watcher, skills)
    hero_path = os.path.join(DATA_DIR, "hero_names.csv")
    android_paths = [
        os.path.join(args.watcher, "astzb", "app", "src", "main", "assets", "herocfg.json"),
        os.path.join(args.watcher, "static", "herocfg.json"),
    ]

    problems = []
    before = _existing_count(hero_path)
    print("%-24s %d entries (was %d)  %s" % ("hero_names.csv", len(catalog), before, hero_path))
    if before and len(catalog) < before:
        problems.append("hero_names.csv would shrink from %d to %d" % (before, len(catalog)))
    print("%-24s %d entries  source=%s" % ("herocfg.json", len(android_config), args.dataset_version))
    for path in android_paths:
        previous = _existing_json_count(path)
        if previous and len(android_config) < previous:
            problems.append("%s would shrink from %d to %d" % (path, previous, len(android_config)))

    skill_path = os.path.join(DATA_DIR, "skill_names.csv")
    before = _existing_count(skill_path)
    print("%-24s %d entries (was %d)  %s" % ("skill_names.csv", len(skills), before, skill_path))
    if before and len(skills) < before:
        problems.append("skill_names.csv would shrink from %d to %d" % (before, len(skills)))

    equipment_path = os.path.join(DATA_DIR, "equipment.json")
    previous_equipment = _existing_equipment_count(equipment_path)
    equipment_count = len(equipment["gears"]) + len(equipment["features"])
    print("%-24s %d entries (was %d)  %s" %
          ("equipment.json", equipment_count, previous_equipment, equipment_path))
    if previous_equipment and equipment_count < previous_equipment:
        problems.append("equipment.json would shrink from %d to %d" %
                        (previous_equipment, equipment_count))
    if problems:
        print("REFUSING: " + "; ".join(problems))
        return 1
    if not args.dry_run:
        _write_catalog(hero_path, catalog)
        for path in android_paths:
            _write_json(path, android_config)
        _write(skill_path, skills, ("skill_id", "name"))
        _write_json(equipment_path, equipment)
    print("dry run, nothing written" if args.dry_run else "written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
