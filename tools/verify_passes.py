"""Verify the pass model against the deployed server.

Checks the migrated state (passes, devices, season memberships), the new admin page, and that the
admin key really is the one we just deployed.
"""

import json
import urllib.error
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()


def get(path):
    request = urllib.request.Request(BASE + path)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            if response.headers.get("Content-Type", "").startswith("text/html"):
                return response.status, body.decode("utf-8", "replace")
            return response.status, json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")[:200]


def main():
    status, body = get("/v1/admin/passes?adminKey=" + urllib.request.quote(ADMIN))
    print("passes ->", status, body if status != 200 else json.dumps(body, ensure_ascii=False))
    assert status == 200, "admin key rejected"
    passes = body.get("passes") or []
    assert passes, "no pass migrated from the legacy invite code"

    status, body = get("/v1/admin/devices?adminKey=" + urllib.request.quote(ADMIN))
    print("devices ->", status)
    for device in (body.get("devices") or []):
        print("   %-18s role=%-5s seasons=%-22s accounts=%s label=%s" % (
            device.get("deviceId"), device.get("role"), device.get("seasons"),
            device.get("accounts"), device.get("label")))
    assert status == 200

    status, html = get("/admin")
    print("admin page ->", status, "bytes", len(html))
    assert status == 200 and "STZB" in html and "<table>" in html

    status, body = get("/v1/admin/passes?adminKey=wrong")
    print("wrong key ->", status)
    assert status == 403

    print("ALL PASS")


if __name__ == "__main__":
    main()
