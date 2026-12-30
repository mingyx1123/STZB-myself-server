"""Confirm the pin-season endpoint is live without actually pinning the real device.

An empty body must be rejected with 400 (validation), which also proves the route exists and is
protected — 404 would mean the deploy did not bring it up.
"""

import json
import urllib.error
import urllib.request

from runtime_config import BASE_URL, require_device_token

BASE = BASE_URL
TOKEN = require_device_token()


def call(method, path, body=None, token=TOKEN):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        try:
            return error.code, json.loads(raw)
        except ValueError:
            return error.code, {"raw": raw[:120]}


def main():
    status, body = call("POST", "/v1/session/season", {"season": "  "})
    print("empty season ->", status, body)
    assert status == 400, "expected validation error, got %s" % status

    status, body = call("GET", "/v1/session")
    print("session ->", status, body)
    assert status == 200 and body.get("ok")

    status, body = call("POST", "/v1/session/season", {"season": "X1"}, token="not-a-token")
    print("no token ->", status, body)
    assert status == 401, "expected 401, got %s" % status
    print("ALL PASS (device season left untouched)")


if __name__ == "__main__":
    main()
