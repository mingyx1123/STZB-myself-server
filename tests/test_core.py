"""Core invariants. Hermetic: temp database, synthetic payloads, no network, no game files.

These lock down the behaviours that were verified by hand during M1, so the M2 refactor
(extracting the parser out of the stzb_watcher checkout) has something to break against.

    py -B -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stzb_server import app, config, gate, ingest, results, store  # noqa: E402

# The system temp area is permission-restricted here (TemporaryDirectory.cleanup() chmods the
# directory and gets denied), so keep test databases inside the workspace.
TMP_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "_testtmp")
os.makedirs(TMP_BASE, exist_ok=True)


def tmpdir():
    """A directory that already exists, not a freshly made one.

    Two constraints shaped this: TemporaryDirectory.cleanup() chmods the directory and this
    sandbox denies permission changes, and sqlite3 cannot create a database inside a directory
    the process has just created. So tests share one known directory and wipe it in tearDown.
    """
    os.makedirs(TMP_BASE, exist_ok=True)
    return TMP_BASE


def drop_tmp(path):
    shutil.rmtree(path, ignore_errors=True)


def battle(battle_id, result=1, atk="攻方A", dfn="守方B", heroes=True):
    """A minimal 0x0a battle object: enough for the parser to emit one record."""
    info = "100442,40,9000,8000,10;100526,40,9000,7000,10;100619,40,9000,6000,10;" if heroes else ""
    return {
        "battle_id": battle_id, "time": 1793800000, "result": result,
        "attack_name": atk, "defend_name": dfn,
        "attack_all_hero_info": info, "defend_all_hero_info": info,
        "attack_advance": "1,0,0,0,0,0;2,0,0,0,0,0;0,0,0,0,0,0;",
        "defend_advance": "0,0,0,0,0,0;1,0,0,0,0,0;0,0,0,0,0,0;",
        "all_skill_info": "1,200001,10,200002,10,200013,10;1,200003,10,200004,10,200014,10;1,200005,10,200006,10,200015,10;"
                          "1,200007,10,200008,10,200016,10;1,200009,10,200010,10,200017,10;1,200011,10,200012,10,200018,10;",
        "fight_type": 0, "is_npc": 0,
    }


class ResultSemantics(unittest.TestCase):
    """The mapping the server uses. The old local tool disagreed on 0 and 2/6, which is why its
    historical win rates are not comparable with anything this service reports."""

    def test_attacker_wins(self):
        for code in (1, 7, 11):
            self.assertEqual(results.outcome("atk", code), results.WIN, code)
            self.assertEqual(results.outcome("def", code), results.LOSE, code)

    def test_defender_wins(self):
        for code in (2, 6, 12):
            self.assertEqual(results.outcome("def", code), results.WIN, code)
            self.assertEqual(results.outcome("atk", code), results.LOSE, code)

    def test_zero_is_a_draw_not_a_defender_win(self):
        # the old tool's RESULT_MAP said 0 = defender win; this asserts the corrected reading
        self.assertEqual(results.outcome("atk", 0), results.DRAW)
        self.assertEqual(results.outcome("def", 0), results.DRAW)

    def test_rout_and_mutual_are_draws(self):
        for code in (3, 4, 5, 8, 9, 10, 13, 14, 15):
            self.assertEqual(results.outcome("atk", code), results.DRAW, code)

    def test_every_code_is_mapped(self):
        for code in range(16):
            self.assertIn(results.outcome("atk", code), (results.WIN, results.DRAW, results.LOSE))


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.db = os.path.join(self.tmp, "t.db")
        self.conn = store.open_database(self.db)

    def tearDown(self):
        self.conn.close()
        drop_tmp(self.tmp)

    def test_schema_is_idempotent(self):
        store.ensure_schema(self.conn)
        store.ensure_schema(self.conn)
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(battle_heroes)")}
        self.assertIn("star", columns)

    def test_upsert_is_idempotent_by_battle_id(self):
        payload = [0, [battle(1001)]]
        first = ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": payload}])
        second = ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": payload}])
        self.assertEqual(first["inserted"], 1)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(second["duplicate"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0], 1)

    def test_same_battle_from_two_uploaders_is_stored_once(self):
        """The whole reason 30 players can share one server without the data multiplying."""
        payload_a = [0, [battle(2002)]]
        payload_b = [{"battle_id": 2002, "time": 1793800000, "result": 1,
                      "attack_name": "攻方A", "defend_name": "守方B"}]
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": payload_a}])
        stats = ingest.ingest_payloads(self.conn, [{"msg_id": 92, "payload": [payload_b]}])
        self.assertEqual(stats["inserted"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0], 1)

    def test_red_level_is_persisted(self):
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(3003)]]}])
        red = self.conn.execute("SELECT MAX(star) FROM battle_heroes").fetchone()[0]
        self.assertGreater(red or 0, 0, "battle_heroes.star was not populated")

    def test_season_is_recorded(self):
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(4004)]]}], season="X6083")
        row = self.conn.execute("SELECT season FROM battles_v2 WHERE battle_id=4004").fetchone()
        self.assertEqual(row[0], "X6083")

    def test_empty_season_becomes_its_own_bucket(self):
        """Unlabelled uploads must not look like any real season."""
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(4005)]]}])
        row = self.conn.execute("SELECT season FROM battles_v2 WHERE battle_id=4005").fetchone()
        self.assertEqual(row[0], store.UNKNOWN_SEASON)

    def test_season_queries_are_isolated(self):
        """A season-scoped read must never borrow rows from another season."""
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(4101)]]}], season="S1")
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(4102)]]}], season="S2")
        seasons = {row["battle_id"]: row["season"] for row in self.conn.execute(
            "SELECT battle_id, season FROM battles_v2")}
        self.assertEqual(seasons[4101], "S1")
        self.assertEqual(seasons[4102], "S2")
        ids_s1 = {row["battle_id"] for row in store.battle_rows(self.conn, "S1")}
        ids_s2 = {row["battle_id"] for row in store.battle_rows(self.conn, "S2")}
        self.assertEqual(ids_s1, {4101})
        self.assertEqual(ids_s2, {4102})

    def test_same_battle_id_across_seasons_is_dropped_not_duplicated(self):
        """Documents the known limitation: battle_id alone is the key.

        The game keeps ids unique per world+season, so a repeat inside one season is noise; but a
        new season reusing an id is silently ignored. Fixing that needs a composite key.
        """
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(4200)]]}], season="S1")
        stats = ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(4200)]]}], season="S2")
        self.assertEqual(stats["inserted"], 0)
        row = self.conn.execute("SELECT season FROM battles_v2 WHERE battle_id=4200").fetchone()
        self.assertEqual(row[0], "S1")

    def test_latest_season_follows_newest_battle(self):
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [battle(4301)]]}], season="S1")
        older = self.conn.execute("SELECT time FROM battles_v2 WHERE battle_id=4301").fetchone()[0]
        self.conn.execute("UPDATE battles_v2 SET time=? WHERE battle_id=4301", (older,))
        payload = [0, [battle(4302)]]
        payload[1][0]["time"] = older + 100
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": payload}], season="S2")
        self.assertEqual(store.latest_season(self.conn), "S2")


class Ingest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.conn = store.open_database(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        self.conn.close()
        drop_tmp(self.tmp)

    def test_bad_items_do_not_kill_the_batch(self):
        stats = ingest.ingest_payloads(self.conn, [
            {"msg_id": 10, "payload": "not-a-list"},
            {"msg_id": 0, "payload": [0, [battle(5005)]]},
            {"msg_id": 10, "payload": [0, [battle(5006)]]},
        ])
        self.assertEqual(stats["received"], 3)
        self.assertEqual(stats["failed"], 1)
        self.assertEqual(stats["inserted"], 1)

    def test_unknown_message_id_yields_nothing(self):
        stats = ingest.ingest_payloads(self.conn, [{"msg_id": 999, "payload": [0, [battle(6006)]]}])
        self.assertEqual(stats["inserted"], 0)
        self.assertEqual(stats["failed"], 0)


class InviteGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.conn = store.open_database(os.path.join(self.tmp, "t.db"))
        gate.ensure_tables(self.conn)
        gate.bootstrap(self.conn, invite_code="CODE-A", admin_key="ADMIN-KEY")

    def tearDown(self):
        self.conn.close()
        drop_tmp(self.tmp)

    def test_wrong_code_rejected(self):
        self.assertIsNone(gate.enroll(self.conn, "nope", "phone"))

    def test_enroll_then_verify(self):
        result = gate.enroll(self.conn, "CODE-A", "phone-A")
        self.assertTrue(result["token"].startswith("stg_"))
        verified = gate.verify(self.conn, result["token"])
        self.assertEqual(verified["deviceId"], result["deviceId"])
        self.assertEqual(verified["label"], "phone-A")
        self.assertEqual(verified["role"], "user")
        self.assertEqual(verified["seasons"], [""])

    def test_only_a_hash_is_stored(self):
        result = gate.enroll(self.conn, "CODE-A", "phone-A")
        rows = self.conn.execute("SELECT token_hash FROM gate_devices").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0][0], result["token"])
        self.assertEqual(len(rows[0][0]), 64)

    def test_a_new_pass_leaves_existing_devices_alone(self):
        device = gate.enroll(self.conn, "CODE-A", "phone-A")
        created = gate.create_pass(self.conn, "ADMIN-KEY", "S2", "second", 30)
        self.assertTrue(created["code"].startswith("STZB-"))
        # The old code stops accepting new devices, existing tokens keep working.
        self.assertTrue(gate.revoke_pass(self.conn, "ADMIN-KEY", "migrated-placeholder"))
        verified = gate.verify(self.conn, device["token"])
        self.assertIsNotNone(verified)
        self.assertEqual(verified["seasons"], [""])

    def test_device_can_add_a_second_season(self):
        device = gate.enroll(self.conn, "CODE-A", "phone-A")
        created = gate.create_pass(self.conn, "ADMIN-KEY", "S2", "second", 30)
        added = gate.enroll(self.conn, created["code"], "phone-A", token=device["token"])
        self.assertEqual(sorted(added["seasons"]), ["", "S2"])
        verified = gate.verify(self.conn, device["token"])
        self.assertEqual(sorted(verified["seasons"]), ["", "S2"])

    def test_capacity_is_enforced(self):
        created = gate.create_pass(self.conn, "ADMIN-KEY", "S3", "small", 1)
        self.assertIsNotNone(gate.enroll(self.conn, created["code"], "phone-1"))
        self.assertIsNone(gate.enroll(self.conn, created["code"], "phone-2"))

    def test_revoke_only_affects_one_device(self):
        a = gate.enroll(self.conn, "CODE-A", "phone-A")
        b = gate.enroll(self.conn, "CODE-A", "phone-B")
        self.assertTrue(gate.revoke_device(self.conn, "ADMIN-KEY", a["deviceId"]))
        self.assertIsNone(gate.verify(self.conn, a["token"]))
        self.assertIsNotNone(gate.verify(self.conn, b["token"]))

    def test_accounts_are_aggregated_and_trimmed(self):
        device = gate.enroll(self.conn, "CODE-A", "phone-A")
        gate.record_accounts(self.conn, device["deviceId"],
                             [{"name": "天牛星", "count": 3}, {"name": "小号", "count": 1}])
        gate.record_accounts(self.conn, device["deviceId"], [{"name": "天牛星", "count": 2}])
        top = gate.top_accounts(self.conn, device["deviceId"])
        self.assertEqual(top[0]["name"], "天牛星")
        self.assertEqual(top[0]["sightings"], 5)
        self.assertEqual(len(top), 2)

    def test_account_uid_is_kept_and_never_wiped(self):
        """msg 21 carries only the owner's name; the id comes from the world scene, sometimes later.

        A report that could not resolve the id must not blank out one that already arrived.
        """
        device = gate.enroll(self.conn, "CODE-A", "phone-A")
        gate.record_accounts(self.conn, device["deviceId"],
                             [{"name": "茶颜丨无形", "count": 2, "uid": 6021417}])
        gate.record_accounts(self.conn, device["deviceId"], [{"name": "茶颜丨无形", "count": 1}])
        top = gate.top_accounts(self.conn, device["deviceId"])
        self.assertEqual(top[0]["uid"], 6021417)
        self.assertEqual(top[0]["sightings"], 3)

    def test_admin_operations_need_the_admin_key(self):
        self.assertFalse(gate.revoke_device(self.conn, "wrong", "any"))
        self.assertIsNone(gate.create_pass(self.conn, "wrong", "S9"))


class SessionRoute(unittest.TestCase):
    """The phone calls /v1/session right after enrolling.

    It returned HTTP 500 for *every* caller for a while, because the route called a
    `gate.invite_season()` that was never written. Health, enrollment and ingest all kept working, so
    nothing noticed. These are the three ways a caller can authenticate.
    """

    def setUp(self):
        self.tmp = tmpdir()
        self.db_path = os.path.join(self.tmp, "session.db")
        self.saved = (config.DB_PATH, config.TOKEN)
        config.DB_PATH = self.db_path
        config.TOKEN = "static-token"
        self.app = app.create_app(self.db_path)
        self.client = self.app.test_client()
        self.conn = store.connect(self.db_path)
        gate.ensure_tables(self.conn)
        gate.bootstrap(self.conn, invite_code="CODE-A", admin_key="ADMIN-KEY")
        self.device = gate.enroll(self.conn, "CODE-A", "phone-A")

    def tearDown(self):
        self.conn.close()
        config.DB_PATH, config.TOKEN = self.saved
        drop_tmp(self.tmp)

    def test_anonymous_is_rejected(self):
        self.assertEqual(self.client.get("/v1/session").status_code, 401)

    def test_device_sees_its_own_season(self):
        response = self.client.get("/v1/session",
                                   headers={"Authorization": "Bearer " + self.device["token"]})
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["kind"], "device")
        self.assertEqual(payload["deviceId"], self.device["deviceId"])
        self.assertEqual(payload["label"], "phone-A")
        self.assertEqual(payload["seasons"], [""])

    def test_static_token_and_admin_key_are_accepted(self):
        static = self.client.get("/v1/session", headers={"Authorization": "Bearer static-token"})
        self.assertEqual(static.status_code, 200)
        self.assertEqual(static.get_json()["kind"], "static")
        admin = self.client.get("/v1/session", headers={"X-STZB-Admin": "ADMIN-KEY"})
        self.assertEqual(admin.status_code, 200)
        self.assertEqual(admin.get_json()["kind"], "admin")

    def test_invite_season_is_reported(self):
        payload = self.client.get(
            "/v1/session", headers={"Authorization": "Bearer static-token"}).get_json()
        self.assertIn("inviteSeason", payload)
        self.assertIsInstance(payload["inviteSeason"], str)


def team_battle(battle_id, team_id, when, side="atk", name="玩家A"):
    """A battle report whose attacker/defender carries a physical army id (`attack_idu`)."""
    body = battle(battle_id, atk=name if side == "atk" else "对手", dfn="对手" if side == "atk" else name)
    body["time"] = when
    if side == "atk":
        body["attack_idu"] = "%d,100,200,300" % team_id
    else:
        body["defend_idu"] = "%d,101,201,301" % team_id
    return body


class ArmyLineups(unittest.TestCase):
    """`GET /v1/army-lineups` — the overlay's "who is this army" answer.

    Ported from the reference client's `army_report_index` lookup (`enemy_store.go:137-176`): the newest
    report for an army id wins, and the lookup is strictly per season, because the same army id means a
    different army in another season.
    """

    def setUp(self):
        self.tmp = tmpdir()
        self.db_path = os.path.join(self.tmp, "lineups.db")
        self.saved = (config.DB_PATH, config.TOKEN)
        config.DB_PATH = self.db_path
        config.TOKEN = "static-token"
        self.app = app.create_app(self.db_path)
        self.client = self.app.test_client()
        self.conn = store.connect(self.db_path)
        gate.ensure_tables(self.conn)
        gate.bootstrap(self.conn, invite_code="CODE-A", admin_key="ADMIN-KEY")

    def tearDown(self):
        self.conn.close()
        config.DB_PATH, config.TOKEN = self.saved
        drop_tmp(self.tmp)

    def ingest(self, season, *battles):
        payload = [0, list(battles)]
        stats = ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": payload}], season=season)
        self.assertEqual(stats["inserted"], len(battles))

    def test_newest_report_wins(self):
        self.ingest("S1", team_battle(5001, 7001, 1790000000), team_battle(5002, 7001, 1790009000))
        items = store.army_lineups(self.conn, "S1", ["7001"])
        self.assertEqual(list(items), ["7001"])
        self.assertEqual(items["7001"]["battleId"], 5002)
        self.assertEqual(len(items["7001"]["heroes"]), 3)
        self.assertEqual(items["7001"]["side"], "atk")

    def test_defender_side_is_looked_up_too(self):
        self.ingest("S1", team_battle(5101, 7101, 1790000000, side="def", name="守方B"))
        items = store.army_lineups(self.conn, "S1", ["7101"])
        self.assertEqual(items["7101"]["side"], "def")
        self.assertEqual(items["7101"]["player"], "守方B")

    def test_another_season_never_matches(self):
        self.ingest("S1", team_battle(5201, 7201, 1790000000))
        self.assertEqual(store.army_lineups(self.conn, "S2", ["7201"]), {})
        self.assertEqual(store.army_lineups(self.conn, "", ["7201"]), {})

    def test_unknown_and_invalid_ids_are_ignored(self):
        self.ingest("S1", team_battle(5301, 7301, 1790000000))
        self.assertEqual(list(store.army_lineups(self.conn, "S1", ["999999", "abc", "-1", "0"])), [])
        items = store.army_lineups(self.conn, "S1", ["abc", "7301", "7301"])
        self.assertEqual(list(items), ["7301"])

    def test_route_answers_for_a_tooling_caller(self):
        self.ingest("S1", team_battle(5401, 7401, 1790000000))
        response = self.client.get("/v1/army-lineups?season=S1&ids=7401",
                                   headers={"Authorization": "Bearer static-token"})
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["season"], "S1")
        self.assertIn("7401", payload["items"])

    def test_route_is_not_public_and_caps_the_batch(self):
        self.assertEqual(self.client.get("/v1/army-lineups?ids=1").status_code, 401)
        too_many = ",".join(str(1000 + index) for index in range(store.MAX_LINEUP_IDS + 1))
        response = self.client.get("/v1/army-lineups?season=S1&ids=" + too_many,
                                   headers={"Authorization": "Bearer static-token"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"]["code"], "INVALID_INPUT")

    def test_a_battle_without_army_ids_keeps_a_raw_sample(self):
        # The Android client's battle object has no `attack_idu`, so the army id it should be matched by
        # is still unknown. The probe is what turns "unknown" into "one look at the keys".
        body = battle(5501)
        payload = [0, [body]]
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": payload, "source": "android"}],
                               season="S1")
        row = self.conn.execute(
            "SELECT msg_id, source, season, payload FROM battle_field_samples WHERE battle_id=5501").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["source"], "android")
        self.assertEqual(row["season"], "S1")
        self.assertIn("attack_name", row["payload"])

    def test_a_battle_with_army_ids_is_not_sampled(self):
        self.ingest("S1", team_battle(5601, 7601, 1790000000))
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM battle_field_samples WHERE battle_id=5601").fetchone())

class SnapshotHeroTypes(unittest.TestCase):
    """Team lineups in the snapshot carry their canonical troop-kind string ("223" = 步步骑)."""

    def setUp(self):
        self.tmp = tmpdir()
        self.db = os.path.join(self.tmp, "snap.db")
        self.conn = store.open_database(self.db)

    def tearDown(self):
        self.conn.close()
        drop_tmp(self.tmp)

    def kinds(self, text, defense=False):
        from stzb_server import lineup
        return lineup._hero_kinds(text, defense)

    def test_attackerStringPadsAtTheFront(self):
        self.assertEqual("223", self.kinds("0,2,2,3,"))

    def test_defenderStringPadsAtTheBack(self):
        self.assertEqual("333", self.kinds("43,43,43,0,", True))

    def test_twoHeroTeamYieldsTwoKinds(self):
        self.assertEqual("22", self.kinds("0,2,2,0,"))

    def test_snapshot_carriesTheKindString(self):
        body = battle(5701)
        body["attack_hero_type"] = "0,2,2,3,"
        body["defend_hero_type"] = "43,43,43,0,"
        ingest.ingest_payloads(self.conn, [{"msg_id": 10, "payload": [0, [body]]}], season="S1")
        from stzb_server import snapshot
        snap = snapshot.mobile_snapshot(self.conn, "S1")
        team = snap["players"]["攻方A"]["teams"][0]
        self.assertEqual("223", team["heroTypes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
