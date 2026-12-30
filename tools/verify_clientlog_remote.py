"""End-to-end check of the live diagnostics endpoints on the VPS.

Posts one payload with the static token, then reads it back through the admin endpoint, so both
halves of the pipe are proven against the deployed service rather than a local test client.
"""

import json
import sys
import urllib.request

from runtime_config import BASE_URL, require_admin_key, require_server_token

BASE = BASE_URL
TOKEN = require_server_token()
ADMIN = require_admin_key()
failures = []


def check(name, condition, detail=""):
    print(("  PASS " if condition else "  FAIL ") + name + ((" :: " + detail) if detail and not condition else ""))
    if not condition:
        failures.append(name)


def post(path, payload, token):
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        BASE + path, data=data, method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token,
                 "X-STZB-Device": "pc-selftest", "User-Agent": "stzb-selftest"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def get(path):
    request = urllib.request.Request(BASE + path, headers={"User-Agent": "stzb-selftest"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def main():
    print("1) 健康检查")
    status, body = get("/v1/health")
    check("health 200", status == 200, str(status))
    print("     battles=%s devices=%s" % (body.get("battles"), body.get("devices")))

    print("2) 无令牌上报")
    try:
        post("/v1/client/log", {"kind": "crash", "body": "x"}, "wrong-token")
        check("401 expected", False, "request was accepted")
    except urllib.error.HTTPError as error:
        check("401 without valid token", error.code == 401, str(error.code))

    print("3) 带令牌上报")
    status, body = post("/v1/client/log",
                        {"kind": "selftest", "body": "remote selftest payload " + BASE,
                         "appVersion": "1.0.4", "device": "pc-selftest"}, TOKEN)
    check("upload 200", status == 200, str(status))
    check("stored", bool(body.get("stored")), json.dumps(body, ensure_ascii=False))
    print("     stored=%s" % body.get("stored"))

    print("4) 管理端读回")
    status, body = get("/v1/admin/client-logs?adminKey=%s&limit=3" % ADMIN)
    check("admin 200", status == 200, str(status))
    entries = body.get("entries") or []
    check("has entries", len(entries) >= 1, json.dumps(body, ensure_ascii=False)[:200])
    if entries:
        check("selftest visible", "remote selftest payload" in entries[0]["text"], entries[0]["text"][:160])
        print("     newest=%s (%d B)" % (entries[0]["name"], entries[0]["size"]))

    print("")
    if failures:
        print("FAILED: %s" % ", ".join(failures))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
