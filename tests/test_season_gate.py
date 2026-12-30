"""Season-bound access, end to end through the HTTP surface.

Locks in the policy: one pass = one season, a device is bound to it, the server ignores a season the
client claims, and tooling keeps unrestricted access.

This replaces the old `tools/test_season_gate.py`, which still exercised the pre-pass API
(`/v1/gate/rotate`, a `season` column on the device) and had been failing for a while. A test that
cannot pass teaches nothing, so it was ported instead of patched.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stzb_server import app, config, gate, store  # noqa: E402
from tests.test_core import TMP_BASE, battle, drop_tmp  # noqa: E402


class SeasonScope(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_BASE, exist_ok=True)
        self.db_path = os.path.join(TMP_BASE, "season_scope.db")
        self.saved = (config.DB_PATH, config.TOKEN, config.ADMIN_KEY, config.INVITE_SEASON)
        config.DB_PATH = self.db_path
        config.TOKEN = "static-token"
        config.ADMIN_KEY = "admin-key"
        config.INVITE_SEASON = ""
        self.app = app.create_app(self.db_path)
        self.client = self.app.test_client()
        self.conn = store.connect(self.db_path)
        gate.ensure_tables(self.conn)
        gate.bootstrap(self.conn, invite_code="INVITE-S1", admin_key="admin-key", season="S1")
        self.device = gate.enroll(self.conn, "INVITE-S1", "test")
        self.device_headers = {"Authorization": "Bearer " + self.device["token"]}
        self.static_headers = {"Authorization": "Bearer static-token"}

    def tearDown(self):
        self.conn.close()
        (config.DB_PATH, config.TOKEN, config.ADMIN_KEY, config.INVITE_SEASON) = self.saved
        drop_tmp(TMP_BASE)

    def ingested_season(self, battle_id):
        row = self.conn.execute("SELECT season FROM battles_v2 WHERE battle_id=?",
                                (battle_id,)).fetchone()
        return row[0] if row else None

    def test_enrolment_carries_the_pass_season(self):
        self.assertEqual(self.device["season"], "S1")
        body = self.client.get("/v1/session", headers=self.device_headers).get_json()
        self.assertEqual(body["season"], "S1")
        self.assertEqual(body["kind"], "device")
        self.assertEqual(body["role"], "user")

    def test_a_device_cannot_write_another_season(self):
        response = self.client.post("/v1/ingest", headers=self.device_headers,
                                    json={"season": "S9", "items": [
                                        {"msg_id": 10,
                                         "payload": [0, [battle(9101, 1, "设备攻", "设备守")]]}]})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(self.ingested_season(9101), "S1")

    def test_a_device_cannot_read_another_season(self):
        self.client.post("/v1/ingest", headers=self.static_headers,
                         json={"season": "S7", "items": [
                             {"msg_id": 10, "payload": [0, [battle(9102, 1, "别人攻", "别人守")]]}]})
        body = self.client.get("/v1/mobile/snapshot?season=S7",
                               headers=self.device_headers).get_json()
        self.assertEqual(body["season"], "S1")
        names = {name for name in (body.get("players") or {})}
        self.assertNotIn("别人攻", names)

    def test_tooling_is_not_scoped(self):
        self.client.post("/v1/ingest", headers=self.static_headers,
                         json={"season": "S7", "items": [
                             {"msg_id": 10, "payload": [0, [battle(9103, 1, "脚本攻", "脚本守")]]}]})
        self.assertEqual(self.ingested_season(9103), "S7")
        body = self.client.get("/v1/mobile/snapshot?season=S7",
                               headers=self.static_headers).get_json()
        self.assertEqual(body["season"], "S7")

    def test_an_unbound_device_may_pin_exactly_once(self):
        # A pass with an empty season is the legacy case: enrolment grants no season, so the device
        # is allowed to pin one itself - once. create_pass refuses an empty season, hence the row.
        self.conn.execute(
            "INSERT INTO gate_passes(pass_id, code_hash, code, season, label, capacity, used, "
            "created_at) VALUES(?,?,?,?,?,?,?,0)",
            ("manualpass", gate._hash("STZB-NOSEASON"), "STZB-NOSEASON", "", "manual", 5, 0))
        self.conn.commit()
        enrolled = gate.enroll(self.conn, "STZB-NOSEASON", "unbound")
        self.assertEqual(enrolled["season"], "")
        headers = {"Authorization": "Bearer " + enrolled["token"]}

        first = self.client.post("/v1/session/season", headers=headers, json={"season": "X6489"})
        self.assertEqual(first.status_code, 200, first.get_data(as_text=True))
        self.assertEqual(self.client.get("/v1/session", headers=headers).get_json()["season"],
                         "X6489")

        second = self.client.post("/v1/session/season", headers=headers, json={"season": "X7777"})
        self.assertEqual(second.status_code, 403)
        self.assertEqual(second.get_json()["error"]["code"], "ALREADY_PINNED")

    def test_pin_is_refused_when_already_bound(self):
        response = self.client.post("/v1/session/season", headers=self.device_headers,
                                    json={"season": "X6489"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["error"]["code"], "ALREADY_PINNED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
