"""Failure backoff for the two doors that do not need a secret to knock on.

Nothing here is a wall: the service has one admin key and a handful of pass codes, and an attacker
who can guess either gets everything. What this module does is make guessing pointless. Each key
(one client, one pass attempt) is allowed a few failures, and then the next failure costs an
exponentially longer wait. A success clears the record.

Deliberate choices:

* in memory, not in the database — a strike counter is worthless after a restart, and writing one to
  sqlite would turn an attack into disk churn;
* keyed by client address *and* device fingerprint, because mobile carriers put hundreds of users
  behind one address and a shared-IP lockout would take out innocent phones;
* the same key failing again after the window has passed starts its strike ladder over, so a busy
  legit user who mistypes a code twice a week never notices.

The server runs one process, so no cross-process sharing is needed. If that changes, this file is
the thing to revisit.
"""

import math
import threading
import time


class FailureBackoff:
    """`limit` failures inside `window` seconds, then a doubling lockout up to `max_delay`."""

    def __init__(self, limit, window, base_delay, max_delay):
        self.limit = max(1, int(limit))
        self.window = max(1.0, float(window))
        self.base_delay = max(1.0, float(base_delay))
        self.max_delay = max(self.base_delay, float(max_delay))
        self._lock = threading.Lock()
        # key -> [failures, window_started, last_failure, blocked_until, strikes]
        self._state = {}

    def retry_after(self, key, now=None):
        """0 when the key may try again, otherwise the seconds it must wait."""
        now = now if now is not None else time.time()
        with self._lock:
            state = self._state.get(key)
            if not state:
                return 0
            if state[3] > now:
                return int(math.ceil(state[3] - now))
            if now - state[2] > self.window:
                self._state.pop(key, None)
            return 0

    def failure(self, key, now=None):
        """Record one failure; returns the retry-after this failure earned (0 = still allowed)."""
        now = now if now is not None else time.time()
        with self._lock:
            state = self._state.get(key)
            if state is None or (now - state[2] > self.window and state[3] <= now):
                # First failure, or the previous window is long gone: start the ladder over.
                state = [0, now, now, 0.0, 0]
                self._state[key] = state
            state[0] += 1
            state[2] = now
            if state[0] < self.limit:
                return 0
            delay = min(self.max_delay, self.base_delay * (2 ** state[4]))
            state[4] += 1
            state[3] = now + delay
            state[0] = 0
            state[1] = now
            return int(delay)

    def success(self, key):
        with self._lock:
            self._state.pop(key, None)

    def sweep(self, now=None):
        """Forget keys whose state has gone cold. Called opportunistically, not on a timer."""
        now = now if now is not None else time.time()
        with self._lock:
            cold = [key for key, state in self._state.items()
                    if state[3] <= now and now - state[2] > self.window]
            for key in cold:
                self._state.pop(key, None)
            return len(cold)

    def size(self):
        with self._lock:
            return len(self._state)


class Guard:
    """The two limiters the app actually uses, plus the keys they are indexed by."""

    def __init__(self, enroll, admin, trust_forwarded=False):
        self.enroll = enroll
        self.admin = admin
        self.trust_forwarded = trust_forwarded

    def client_id(self, headers, remote_addr):
        """The address a client appears to come from.

        X-Forwarded-For is only believed when the deployment says a proxy sets it; otherwise anyone
        could send a fresh value per request and never hit a limit.
        """
        if self.trust_forwarded:
            forwarded = (headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if forwarded:
                return forwarded
        return remote_addr or "unknown"

    def enroll_key(self, headers, remote_addr, device_id):
        # A shared carrier address must not let one attacker lock out everyone else, so the device
        # fingerprint is part of the key; a missing fingerprint falls back to the bare address.
        base = "enroll:" + self.client_id(headers, remote_addr)
        fingerprint = (device_id or "").strip()[:64]
        return base + "|" + fingerprint if fingerprint else base

    def admin_key(self, headers, remote_addr):
        return "admin:" + self.client_id(headers, remote_addr)

    def sweep(self):
        return self.enroll.sweep() + self.admin.sweep()


def from_config(config):
    return Guard(
        FailureBackoff(config.ENROLL_FAIL_LIMIT, config.ENROLL_FAIL_WINDOW,
                       config.ENROLL_BACKOFF_BASE, config.ENROLL_BACKOFF_MAX),
        FailureBackoff(config.ADMIN_FAIL_LIMIT, config.ADMIN_FAIL_WINDOW,
                       config.ADMIN_BACKOFF_BASE, config.ADMIN_BACKOFF_MAX),
        trust_forwarded=config.TRUST_FORWARDED,
    )
