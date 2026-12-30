"""Admin tool: inspect devices, promote one to admin, and set its season.

The owner's phone enrolled before seasons existed, so it has no season and role=user. This script is the
admin path: promote it, then bind the season once the number is known — no need for the phone to ask.

    py tools/set_season.py devices
    py tools/set_season.py promote f6bcdf5a8c7c656b
    py tools/set_season.py season f6bcdf5a8c7c656b X6489
"""

import json
import sys
import urllib.error
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN_KEY = require_admin_key()


def call(path, payload=None, method=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        BASE + path, data=data, method=method or ("POST" if data else "GET"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        try:
            return error.code, json.loads(raw)
        except ValueError:
            return error.code, {"raw": raw[:200]}


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    action = argv[0]

    if action == "devices":
        status, body = call("/v1/gate/devices?adminKey=" + ADMIN_KEY)
        print(status)
        for device in body.get("devices") or []:
            print("  %-18s role=%-5s season=%-12r label=%s" % (
                device.get("deviceId"), device.get("role"), device.get("season"), device.get("label")))
        return 0 if status == 200 else 1

    if action in ("promote", "demote") and len(argv) >= 2:
        status, body = call("/v1/admin/device-role", {
            "adminKey": ADMIN_KEY, "deviceId": argv[1],
            "role": "admin" if action == "promote" else "user",
        })
        print(status, body)
        return 0 if status == 200 else 1

    if action == "season" and len(argv) >= 3:
        status, body = call("/v1/admin/device-season", {
            "adminKey": ADMIN_KEY, "deviceId": argv[1], "season": argv[2],
        })
        print(status, body)
        return 0 if status == 200 else 1

    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
