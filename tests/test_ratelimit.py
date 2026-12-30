"""Abuse limits: the pass door and the admin door must get expensive to guess.

Two layers are covered. `FailureBackoff` is checked against a fake clock so the ladder is asserted
exactly rather than approximated with sleeps; the route tests then prove the wiring — a wrong secret
records a strike, a right one clears it, and the two doors are counted separately.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stzb_server import app, config, gate, ratelimit, store  # noqa: E402
from tests.test_core import TMP_BASE, drop_tmp  # noqa: E402


class BackoffLadder(unittest.TestCase):
    def test_first_failures_are_free(self):
        backoff = ratelimit.FailureBackoff(limit=3, window=600, base_delay=60, max_delay=600)
        self.assertEqual(backoff.failure("k", now=1000), 0)
        self.assertEqual(backoff.failure("k", now=1010), 0)
        self.assertEqual(backoff.retry_after("k", now=1010), 0)

    def test_lockout_doubles_then_caps(self):
        backoff = ratelimit.FailureBackoff(limit=2, window=600, base_delay=60, max_delay=200)
        self.assertEqual([backoff.failure("k", now=1000 + i) for i in range(2)], [0, 60])
        self.assertEqual(backoff.retry_after("k", now=1030), 31)   # blocked until 1061
        self.assertEqual(backoff.retry_after("k", now=1100), 0)
        # A second round of failed guesses doubles the wait instead of starting over.
        self.assertEqual([backoff.failure("k", now=1100 + i) for i in range(2)], [0, 120])
        self.assertEqual([backoff.failure("k", now=1400 + i) for i in range(2)], [0, 200])
        # Capped: the ladder keeps its shape but never grows past max_delay.
        self.assertEqual([backoff.failure("k", now=1800 + i) for i in range(2)], [0, 200])

    def test_window_expiry_starts_a_new_ladder(self):
        backoff = ratelimit.FailureBackoff(limit=2, window=600, base_delay=60, max_delay=600)
        backoff.failure("k", now=1000)
        self.assertEqual(backoff.failure("k", now=1001), 60)   # first strike
        # Long past the window: the strike count is forgotten too, so this is a fresh ladder.
        self.assertEqual(backoff.failure("k", now=5000), 0)
        self.assertEqual(backoff.failure("k", now=5001), 60)   # not 120

    def test_success_forgets_the_record(self):
        backoff = ratelimit.FailureBackoff(limit=1, window=600, base_delay=60, max_delay=600)
        self.assertEqual(backoff.failure("k", now=1000), 60)
        backoff.success("k")
        self.assertEqual(backoff.retry_after("k", now=1002), 0)

    def test_keys_are_independent(self):
        backoff = ratelimit.FailureBackoff(limit=1, window=600, base_delay=60, max_delay=600)
        backoff.failure("a", now=1000)
        self.assertGreater(backoff.retry_after("a", now=1001), 0)
        self.assertEqual(backoff.retry_after("b", now=1001), 0)

    def test_sweep_forgets_cold_keys(self):
        backoff = ratelimit.FailureBackoff(limit=1, window=10, base_delay=5, max_delay=5)
        backoff.failure("k", now=1000)
        self.assertEqual(backoff.size(), 1)
        self.assertEqual(backoff.sweep(now=2000), 1)
        self.assertEqual(backoff.size(), 0)


class ThrottledRoutes(unittest.TestCase):
    """Route-level wiring, with a limiter small enough to trip in two requests."""

    def setUp(self):
        self.tmp = TMP_BASE
        os.makedirs(self.tmp, exist_ok=True)
        self.db_path = os.path.join(self.tmp, "throttle.db")
        self.saved = (config.DB_PATH, config.TOKEN)
        config.DB_PATH = self.db_path
        config.TOKEN = "static-token"
        self.limiter = ratelimit.Guard(
            ratelimit.FailureBackoff(limit=2, window=600, base_delay=60, max_delay=120),
            ratelimit.FailureBackoff(limit=2, window=600, base_delay=300, max_delay=600))
        self.app = app.create_app(self.db_path, limiter=self.limiter)
        self.client = self.app.test_client()
        self.conn = store.connect(self.db_path)
        gate.ensure_tables(self.conn)
        gate.bootstrap(self.conn, invite_code="CODE-A", admin_key="ADMIN-KEY")
        self.pass_code = gate.create_pass(self.conn, "ADMIN-KEY", "S1", "test", 5)["code"]

    def tearDown(self):
        self.conn.close()
        config.DB_PATH, config.TOKEN = self.saved
        drop_tmp(self.tmp)

    def enroll(self, code, device="fingerprint-1"):
        return self.client.post("/v1/gate/enroll", json={"code": code, "deviceId": device})

    def test_repeated_wrong_codes_are_throttled(self):
        self.assertEqual(self.enroll("STZB-WRONG").status_code, 403)
        self.assertEqual(self.enroll("STZB-WRONG").status_code, 403)
        blocked = self.enroll("STZB-WRONG")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("Retry-After", blocked.headers)
        self.assertEqual(blocked.get_json()["error"]["code"], "RATE_LIMITED")

    def test_a_good_code_is_refused_once_throttled(self):
        self.enroll("STZB-WRONG")
        self.enroll("STZB-WRONG")
        # The lockout is about the client, not the code: guessing gains nothing by getting one right.
        self.assertEqual(self.enroll(self.pass_code).status_code, 429)

    def test_success_clears_the_record(self):
        self.assertEqual(self.enroll("STZB-WRONG").status_code, 403)
        self.assertEqual(self.enroll(self.pass_code).status_code, 200)
        self.assertEqual(self.enroll("STZB-WRONG", device="fingerprint-2").status_code, 403)

    def test_one_device_cannot_lock_out_another(self):
        self.enroll("STZB-WRONG", device="a")
        self.enroll("STZB-WRONG", device="a")
        self.assertEqual(self.enroll(self.pass_code, device="b").status_code, 200)

    def test_admin_door_is_throttled_separately(self):
        bad = {"X-STZB-Admin": "not-the-key"}
        self.assertEqual(self.client.get("/v1/admin/passes", headers=bad).status_code, 403)
        self.assertEqual(self.client.get("/v1/admin/passes", headers=bad).status_code, 403)
        self.assertEqual(self.client.get("/v1/admin/passes", headers=bad).status_code, 429)
        # The pass door keeps its own counter, so it is unaffected.
        self.assertEqual(self.enroll(self.pass_code).status_code, 200)

    def test_the_right_admin_key_still_works(self):
        good = {"X-STZB-Admin": "ADMIN-KEY"}
        self.assertEqual(self.client.get("/v1/admin/passes", headers=good).status_code, 200)
        bad = {"X-STZB-Admin": "nope"}
        self.assertEqual(self.client.get("/v1/admin/passes", headers=bad).status_code, 403)
        self.assertEqual(self.client.get("/v1/admin/passes", headers=good).status_code, 200)


class PassCodeShape(unittest.TestCase):
    def setUp(self):
        self.tmp = TMP_BASE
        os.makedirs(self.tmp, exist_ok=True)
        self.conn = store.open_database(os.path.join(self.tmp, "codes.db"))
        gate.ensure_tables(self.conn)
        gate.bootstrap(self.conn, invite_code="STZB-LEGACY01", admin_key="ADMIN-KEY")

    def tearDown(self):
        self.conn.close()
        drop_tmp(self.tmp)

    def test_new_codes_carry_twelve_hex_digits(self):
        code = gate.create_pass(self.conn, "ADMIN-KEY", "S1")["code"]
        self.assertTrue(code.startswith("STZB-"), code)
        body = code[len("STZB-"):]
        self.assertEqual(len(body), 12)
        self.assertTrue(all(c in "0123456789ABCDEF" for c in body), code)

    def test_short_legacy_codes_still_enroll(self):
        self.assertIsNotNone(gate.enroll(self.conn, "STZB-LEGACY01", "old-phone"))

    def test_input_is_forgiving(self):
        # Lower case, spaces and a missing dash are what a phone keyboard produces.
        for typed in ("stzb-legacy01", " STZB-LEGACY01 ", "STZB LEGACY01", "STZBLEGACY01"):
            self.assertIsNotNone(gate.enroll(self.conn, typed, "phone-" + typed), typed)

    def test_a_wrong_code_is_still_wrong(self):
        self.assertIsNone(gate.enroll(self.conn, "STZB-LEGACY02", "phone"))
        self.assertIsNone(gate.enroll(self.conn, "", "phone"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
