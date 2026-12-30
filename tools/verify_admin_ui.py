"""Verify the redesigned admin surface: header auth, restore actions, revoked filtering data."""

import json
import urllib.error
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()
HEADERS = {"X-STZB-Admin": ADMIN, "Content-Type": "application/json"}


def get(path):
    request = urllib.request.Request(BASE + path, headers=HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            if response.headers.get("Content-Type", "").startswith("text/html"):
                return response.status, raw.decode("utf-8", "replace")
            return response.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")[:160]


def post(path, payload):
    request = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode("utf-8"), method="POST", headers=HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")[:160]


def main():
    print("1) 页面（新 UI）")
    status, html = get("/admin")
    print("   status", status, "bytes", len(html),
          "| dsh 变量:", "--brand: #0f1115" in html, "| 密码框:", 'type="password"' in html)
    assert status == 200 and 'type="password"' in html

    print("2) 头部密钥鉴权（URL 不带 key）")
    status, passes = get("/v1/admin/passes")
    print("   passes ->", status, len((passes or {}).get("passes") or []))
    assert status == 200

    print("3) 错误密钥")
    request = urllib.request.Request(BASE + "/v1/admin/passes", headers={"X-STZB-Admin": "nope"})
    try:
        urllib.request.urlopen(request, timeout=20)
        print("   unexpected success")
        raise SystemExit(1)
    except urllib.error.HTTPError as error:
        print("   ->", error.code)
        assert error.code == 403

    print("4) 停用 / 恢复 设备")
    devices = get("/v1/admin/devices")[1]["devices"]
    target = next((d for d in devices if d["revoked"]), None)
    if target is None:
        print("   没有已撤销设备可测，跳过")
    else:
        device_id = target["deviceId"]
        status, _ = post("/v1/admin/devices/restore", {"deviceId": device_id})
        print("   restore ->", status)
        status, _ = post("/v1/admin/devices/revoke", {"deviceId": device_id})
        print("   revoke again ->", status)

    print("5) 停用 / 恢复 通行证")
    passes = get("/v1/admin/passes")[1]["passes"]
    victim = next((p for p in passes if not p.get("revoked")), None)
    if victim is None:
        print("   没有可用通行证可测，跳过")
    else:
        pass_id = victim["passId"]
        status, _ = post("/v1/admin/passes/revoke", {"passId": pass_id})
        print("   revoke ->", status)
        status, _ = post("/v1/admin/passes/restore", {"passId": pass_id})
        print("   restore ->", status)
        status, after = get("/v1/admin/passes")
        restored = next(p for p in after["passes"] if p["passId"] == pass_id)
        print("   revoked now:", restored["revoked"])
        assert restored["revoked"] is False

    print("ALL PASS")


if __name__ == "__main__":
    main()
