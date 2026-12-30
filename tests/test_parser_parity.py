"""Field-by-field proof that the extracted parser behaves exactly like the original.

Three layers, strongest first:

1. `ReferenceParity` imports stzb_watcher's `realtime_writer` and compares its output with
   `stzb_server.parser` on real captures, record by record, field by field. This is the evidence
   that the extraction was faithful; it skips when the checkout is not on the machine.
2. `GoldenCorpus` compares against `tests/data/parity/expected/`, which was generated from that same
   reference parser and is committed. This runs everywhere, including on a machine that has never
   seen stzb_watcher.
3. `UpsertParity` writes both parsers' records into two databases and compares the tables, because a
   correct record that lands in the wrong column is still a bug.

The corpus is 12 real payloads (6 personal reports, 6 alliance reports, 131 battles) chosen evenly
across a captured season by `tools/export_parity_corpus.py`.
"""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from stzb_server import parser as new_parser  # noqa: E402
from stzb_server import store  # noqa: E402
from stzb_server.parser import names as parser_names  # noqa: E402
from tests.reference_parser import error as reference_error  # noqa: E402
from tests.reference_parser import load as load_reference  # noqa: E402

CORPUS = os.path.join(ROOT, "tests", "data", "parity")
PAYLOADS = os.path.join(CORPUS, "payloads")
EXPECTED = os.path.join(CORPUS, "expected")
WATCHER = os.environ.get("STZB_WATCHER_DIR") or r"F:\code\stzb_watcher"
TMP_BASE = os.path.join(ROOT, "data", "_testtmp")


def reference():
    """The original parser as this server used it, or None when the checkout is absent."""
    return load_reference(WATCHER)


def corpus():
    with open(os.path.join(CORPUS, "manifest.json"), encoding="utf-8") as handle:
        return json.load(handle)["payloads"]


def load_payload(name):
    with open(os.path.join(PAYLOADS, name), encoding="utf-8") as handle:
        return json.load(handle)


def parse_with_new(entry, payload):
    return new_parser.parse_payload(entry["msg_id"], payload, entry["file"])


def parse_with_reference(module, entry, payload):
    if entry["msg_id"] == 10:
        return module.parse_battle_0a(payload, entry["file"])
    return module.parse_battle_5c(payload, entry["file"])


# Deliberate deviations from the reference parser. The 红度 fields are the first one: the reference
# stored `1` for a hero with exactly one 红 and `0` for a hero with 2-5, so a 5红 lineup read as 0.
# tests/test_red_levels.py pins the corrected behaviour; parity keeps covering everything else.
IGNORED_FIELDS = frozenset({
    "star", "atk_total_star", "def_total_star",
    "atk_hero1_star", "atk_hero2_star", "atk_hero3_star",
    "def_hero1_star", "def_hero2_star", "def_hero3_star",
})


def _without_star(value):
    """atk_heroes/def_heroes are lists of dicts that each carry the (deliberately changed) star."""
    if isinstance(value, list):
        return [{k: v for k, v in item.items() if k not in IGNORED_FIELDS}
                if isinstance(item, dict) else item for item in value]
    return value


def compare_records(test, expected, actual, label):
    """Assert equal, but name the record and the field that differs instead of dumping 150 keys."""
    test.assertEqual(len(actual), len(expected), "%s: record count" % label)
    for index, (want, got) in enumerate(zip(expected, actual)):
        missing = sorted(set(want) - set(got) - IGNORED_FIELDS)
        extra = sorted(set(got) - set(want) - IGNORED_FIELDS)
        test.assertFalse(missing, "%s record %d (%s): missing fields %s"
                         % (label, index, want.get("battle_id"), missing))
        test.assertFalse(extra, "%s record %d (%s): unexpected fields %s"
                         % (label, index, want.get("battle_id"), extra))
        for key in want:
            if key in IGNORED_FIELDS:
                continue
            test.assertEqual(_without_star(got[key]), _without_star(want[key]),
                             "%s record %d (%s) field %r"
                             % (label, index, want.get("battle_id"), key))


@unittest.skipUnless(os.path.isdir(PAYLOADS), "parity corpus missing; run tools/export_parity_corpus.py")
class GoldenCorpus(unittest.TestCase):
    def test_every_field_of_every_record(self):
        entries = corpus()
        self.assertEqual(len(entries), 12)
        total = 0
        for entry in entries:
            payload = load_payload(entry["name"])
            with open(os.path.join(EXPECTED, entry["name"]), encoding="utf-8") as handle:
                expected = json.load(handle)
            actual = parse_with_new(entry, payload)
            compare_records(self, expected, actual, entry["name"])
            total += len(actual)
        self.assertEqual(total, 131)

    def test_both_message_shapes_are_covered(self):
        kinds = {entry["msg_id"] for entry in corpus()}
        self.assertEqual(kinds, {10, 92})

    def test_parser_needs_nothing_outside_its_package(self):
        # The deploy used to ship a stzb_watcher checkout; this asserts the dependency is gone.
        import stzb_server.config as config
        self.assertFalse(hasattr(config, "WATCHER_DIR"))
        self.assertTrue(os.path.isdir(parser_names.DATA_DIR))
        self.assertGreaterEqual(len(new_parser.hero_names()), 2000)
        self.assertGreaterEqual(len(new_parser.skill_names()), 6000)
        self.assertEqual(new_parser.hero_name(100442), "黄忠")
        self.assertEqual(new_parser.skill_name(200001), "衣带密诏")


class ReferenceParity(unittest.TestCase):
    """Compare against the original implementation, live."""

    def setUp(self):
        module = reference()
        if module is None:
            self.skipTest(reference_error())

    def test_records_match_the_reference(self):
        module = reference()
        for entry in corpus():
            payload = load_payload(entry["name"])
            expected = parse_with_reference(module, entry, payload)
            actual = parse_with_new(entry, payload)
            compare_records(self, expected, actual, entry["name"])

    def test_upsert_writes_the_same_rows(self):
        module = reference()
        os.makedirs(TMP_BASE, exist_ok=True)
        left_path = os.path.join(TMP_BASE, "parity_reference.db")
        right_path = os.path.join(TMP_BASE, "parity_extracted.db")
        for path in (left_path, right_path):
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.remove(path + suffix)
                except OSError:
                    pass

        left = store.open_database(left_path)
        right = store.open_database(right_path)
        try:
            written = 0
            seen = set()
            for entry in corpus():
                payload = load_payload(entry["name"])
                for record in new_parser.parse_payload(entry["msg_id"], payload, entry["file"]):
                    seen.add(record["battle_id"])
                    if module.upsert_battle_0a(left, record):
                        written += 1
                    new_parser.upsert_battle(right, record)
            # One battle legitimately appears in both a personal and an alliance report, so the
            # count of new rows is the count of distinct battles, not of records.
            self.assertGreaterEqual(len(seen), 125)
            self.assertEqual(written, len(seen))
            self.assertEqual(dump(left, right, self), None)
        finally:
            left.close()
            right.close()

    def test_name_tables_match_the_reference_sources(self):
        """The vendored CSVs are trimmed copies; a trim that loses a name would show up here."""
        module = reference()
        import csv
        heroes = {}
        path = os.path.join(WATCHER, "data", "intelligence", "client-9.2.2", "hero_table.csv")
        with open(path, encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                hero_id = str(row.get("heroid") or "").strip()
                name = (row.get("name") or "").strip()
                if hero_id and name:
                    heroes[hero_id] = name
        # The watcher's runtime table is heroes.json overridden by that CSV.
        runtime = dict(getattr(module, "HERO_NAMES", {}))
        runtime.update(heroes)
        vendored = new_parser.hero_names()
        self.assertEqual(set(runtime), set(vendored))
        for hero_id in sorted(runtime)[:2000]:
            self.assertEqual(vendored[hero_id], runtime[hero_id], "hero %s" % hero_id)


def dump(left, right, test):
    """Compare every row of every table the writer touches. Returns None when equal."""
    tables = ("battles_v2", "battle_heroes", "attendance", "wuxun_log", "power_log")
    for table in tables:
        left_rows = [dict(row) for row in left.execute("SELECT * FROM %s ORDER BY rowid"
                                                       % table).fetchall()]
        right_rows = [dict(row) for row in right.execute("SELECT * FROM %s ORDER BY rowid"
                                                         % table).fetchall()]
        test.assertEqual(len(left_rows), len(right_rows), "%s row count" % table)
        for index, (want, got) in enumerate(zip(left_rows, right_rows)):
            differing = {key: (want[key], got.get(key)) for key in want
                         if want[key] != got.get(key)}
            test.assertFalse(differing, "%s row %d differs: %r" % (table, index, differing))
    return None


if __name__ == "__main__":
    unittest.main(verbosity=2)
