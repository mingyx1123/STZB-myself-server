"""Purging revoked test devices: convenient, but it must not eat the guards that matter.

Deleting a revoked device row also deletes the thing that refuses a reinstall of that fingerprint
("该设备已被停用，重新安装无法恢复"), so the rules under test are:

* a live device is never deleted;
* an admin device is never deleted, even when its label looks like a test label;
* a bulk purge only touches the known test labels;
* dependent rows (season memberships, account sightings) go with it, and nothing else does;
* the default is a dry run.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stzb_server import app, config, gate, store  # noqa: E402
from tests.test_core import TMP_BASE, drop_tmp  # noqa: E402


class PurgeDevices(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_BASE, exist_ok=True)
        self.db_path = os.path.join(TMP_BASE, "purge.db")
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(self.db_path + suffix)
            except OSError:
                pass
        self.saved = (config.DB_PATH, config.ADMIN_KEY)
        config.DB_PATH = self.db_path
        config.ADMIN_KEY = "admin-key"
        self.app = app.create_app(self.db_path)
        self.client = self.app.test_client()
        self.conn = store.connect(self.db_path)
        gate.ensure_tables(self.conn)
        gate.bootstrap(self.conn, invite_code="INVITE-1", admin_key="admin-key", season="S1")

        self.live = self.enroll("real-phone", season="S1")
        self.test_device = self.enroll("verify-gate", season="S1")
        self.abuse = self.enroll("abuse-ok", season="S1")
        self.admin_device = self.enroll("admin-phone", season="S1")
        gate.set_role(self.conn, "admin-key", self.admin_device, "admin")
        for device_id in (self.test_device, self.abuse, self.admin_device):
            gate.revoke_device(self.conn, "admin-key", device_id)
        self.conn.execute("INSERT INTO gate_device_accounts(device_id, account_name, day, "
                          "sightings, first_seen, last_seen) VALUES(?,?,?,?,?,?)",
                          (self.test_device, "小号", "2026-12-07", 3, 0, 0))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        config.DB_PATH, config.ADMIN_KEY = self.saved
        drop_tmp(TMP_BASE)

    def enroll(self, label, season):
        created = gate.create_pass(self.conn, "admin-key", season, label, 10)
        self.assertIsNotNone(created, "could not create a pass for %s" % label)
        return gate.enroll(self.conn, created["code"], label)["deviceId"]

    def purge(self, payload):
        return self.client.post("/v1/admin/devices/purge",
                                headers={"X-STZB-Admin": "admin-key"}, json=payload)

    def remaining(self):
        return {row[0] for row in self.conn.execute("SELECT device_id FROM gate_devices")}

    def test_wrong_admin_key_is_refused(self):
        response = self.client.post("/v1/admin/devices/purge",
                                    headers={"X-STZB-Admin": "nope"},
                                    json={"testOnly": True, "dryRun": False})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(self.remaining()), 4)

    def test_dry_run_is_the_default_and_deletes_nothing(self):
        response = self.purge({"testOnly": True})
        body = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(body["dryRun"])
        self.assertEqual(len(body["deleted"]), 2)          # verify-gate + abuse-ok
        self.assertEqual(len(self.remaining()), 4)

    def test_bulk_purge_takes_only_test_labels(self):
        body = self.purge({"testOnly": True, "dryRun": False}).get_json()
        deleted = {item["deviceId"] for item in body["deleted"]}
        self.assertEqual(deleted, {self.test_device, self.abuse})
        # The live device and the revoked admin device both stay.
        self.assertEqual(self.remaining(), {self.live, self.admin_device})

    def test_dependent_rows_go_with_the_device(self):
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM gate_device_accounts WHERE device_id=?",
            (self.test_device,)).fetchone()[0], 1)
        self.purge({"testOnly": True, "dryRun": False})
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM gate_device_accounts WHERE device_id=?",
            (self.test_device,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM gate_device_seasons WHERE device_id=?",
            (self.test_device,)).fetchone()[0], 0)
        # Passes are untouched: only the device and its own rows are removed.
        self.assertGreaterEqual(self.conn.execute(
            "SELECT COUNT(*) FROM gate_passes").fetchone()[0], 4)

    def test_a_live_device_is_skipped_with_a_reason(self):
        body = self.purge({"deviceIds": [self.live], "dryRun": False}).get_json()
        self.assertEqual(body["deleted"], [])
        self.assertEqual(body["skipped"][0]["deviceId"], self.live)
        self.assertIn("revoke", body["skipped"][0]["reason"])
        self.assertIn(self.live, self.remaining())

    def test_an_admin_device_is_skipped_even_by_id(self):
        body = self.purge({"deviceIds": [self.admin_device], "dryRun": False}).get_json()
        self.assertEqual(body["deleted"], [])
        self.assertIn("admin", body["skipped"][0]["reason"])
        self.assertIn(self.admin_device, self.remaining())

    def test_a_non_test_label_needs_its_id(self):
        # A revoked device with an arbitrary label survives a bulk purge...
        body = self.purge({"testOnly": True, "dryRun": False}).get_json()
        self.assertNotIn(self.admin_device, {item["deviceId"] for item in body["deleted"]})
        # ...and can only be removed when named explicitly (here it is admin, so still refused).
        body = self.purge({"labels": ["admin-phone"], "dryRun": False}).get_json()
        self.assertEqual(body["deleted"], [])

    def test_the_endpoint_is_reachable_without_a_bearer_token(self):
        # It authenticates with the admin header, like the rest of the admin surface.
        response = self.purge({"testOnly": True})
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
