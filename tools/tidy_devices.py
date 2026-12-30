"""Tidy up: promote the current phone to admin, retire the leaked/test identities."""

import json
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()

CURRENT = "42629d49df0eca9f"      # activated through a pass by the current app
RETIRE = [
    "f6bcdf5a8c7c656b",           # baked token from the old build (leaked)
    "13362c046ead2fa9",           # created by my own gate verification script
    "1c7488af7c7dec39",
]


def post(path, payload):
    request = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8", "replace") or "{}")


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    status, body = post("/v1/admin/devices/role",
                        {"adminKey": ADMIN, "deviceId": CURRENT, "role": "admin"})
    print("promote %s -> %s %s" % (CURRENT, status, body.get("ok")))

    for device_id in RETIRE:
        status, body = post("/v1/admin/devices/revoke", {"adminKey": ADMIN, "deviceId": device_id})
        print("revoke %s -> %s %s" % (device_id, status, body.get("ok")))

    devices = get("/v1/admin/devices?adminKey=" + urllib.request.quote(ADMIN))["devices"]
    print("\nfinal:")
    for device in devices:
        print("  %-18s role=%-5s seasons=%-20s revoked=%s label=%s" % (
            device["deviceId"], device["role"], device["seasons"],
            device["revoked"], device["label"]))


if __name__ == "__main__":
    main()
