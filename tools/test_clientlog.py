"""Exercise the phone-diagnostics endpoints without starting a real server.

Runs the app factory with a throwaway data dir, posts one diagnostics payload with the static
token, and reads it back through the admin endpoint.
"""

import json
import os
import shutil
import sys

TMP = r"F:\code\stzb_server\data\_test_clientlog"
os.environ["STZB_SERVER_DATA"] = TMP
os.environ["STZB_SERVER_DB"] = os.path.join(TMP, "test.db")
os.environ["STZB_SERVER_TOKEN"] = "test-token"
os.environ["STZB_ADMIN_KEY"] = "test-admin"
os.environ["STZB_INVITE_CODE"] = "TEST-CODE"
sys.path.insert(0, r"F:\code\stzb_server")

shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)

from stzb_server.app import create_app  # noqa: E402  (env must be set first)

failures = []


def check(name, condition, detail=""):
    print(("  PASS " if condition else "  FAIL ") + name + ((" :: " + detail) if detail and not condition else ""))
    if not condition:
        failures.append(name)


def main():
    app = create_app()
    client = app.test_client()

    print("1) 未带令牌应被拒")
    response = client.post("/v1/client/log", json={"kind": "crash", "body": "trace"})
    check("401 without token", response.status_code == 401, str(response.status_code))

    print("2) 带静态令牌可上报")
    response = client.post(
        "/v1/client/log",
        json={"kind": "crash", "body": "java.lang.IllegalStateException: boom\n\tat X.y(Z.kt:1)",
              "appVersion": "1.0.3", "device": "Pixel-Test"},
        headers={"Authorization": "Bearer test-token", "X-STZB-Device": "Pixel-Test"},
    )
    check("upload ok", response.status_code == 200, response.get_data(as_text=True)[:200])
    stored = (response.get_json() or {}).get("stored") or ""
    check("stored name mentions device", "Pixel-Test" in stored, stored)

    print("3) 空 body 应被拒")
    response = client.post("/v1/client/log", json={"kind": "crash", "body": "   "},
                           headers={"Authorization": "Bearer test-token"})
    check("400 on empty body", response.status_code == 400, str(response.status_code))

    print("4) 管理端能读回内容")
    response = client.get("/v1/admin/client-logs?adminKey=test-admin&limit=5")
    check("admin ok", response.status_code == 200, str(response.status_code))
    payload = response.get_json() or {}
    entries = payload.get("entries") or []
    check("has entry", len(entries) >= 1, json.dumps(payload)[:200])
    if entries:
        check("content kept", "IllegalStateException" in entries[0]["text"], entries[0]["text"][:200])
        check("header has kind", "kind: crash" in entries[0]["text"])

    print("5) 错误管理密钥应被拒")
    response = client.get("/v1/admin/client-logs?adminKey=wrong")
    check("403 on bad key", response.status_code == 403, str(response.status_code))

    print("")
    if failures:
        print("FAILED: %s" % ", ".join(failures))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    code = main()
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)
