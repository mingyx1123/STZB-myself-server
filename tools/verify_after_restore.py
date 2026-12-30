"""Smoke test a restore from a client's point of view.

A restore can be counted a success by `SELECT COUNT(*)` and still be useless: pass rows can come
back without their code column, device tokens can point at nothing, or the season a client asks for
can stop resolving. This enrolls a throwaway device through the real pass code, reads a page of
battles with that device token, and then revokes the test device.

The revoked device it leaves behind is labelled `restore-check`; clean it up from the admin page
("清理已停用的测试设备") or with `POST /v1/admin/devices/purge {"testOnly": true}`.

    py tools/verify_after_restore.py --base-url http://39.106.188.50:8790 \
        --code STZB-XXXX --admin-key KEY --season unlabelled
"""

import argparse
import json
import sys
import urllib.error
import urllib.request

from runtime_config import BASE_URL

DEVICE_ID = "0123456789abcdef"  # distinct from any real fingerprint we issue


def request(base, path, payload=None, headers=None, method=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data,
                                 method=method or ("POST" if data else "GET"))
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        try:
            return error.code, json.loads(body)
        except ValueError:
            return error.code, {"raw": body}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--code", required=True, help="a live pass code")
    parser.add_argument("--admin-key", required=True)
    parser.add_argument("--season", default="")
    args = parser.parse_args()

    problems = []

    status, payload = request(args.base_url, "/v1/health")
    print("health:", status, payload)
    if status != 200 or not payload.get("ok"):
        problems.append("health is not ok")

    status, enrolled = request(args.base_url, "/v1/gate/enroll", {
        "code": args.code, "deviceId": DEVICE_ID, "deviceName": "restore-check"})
    # A previous run revoked this fingerprint, and the server deliberately refuses a revoked
    # fingerprint on reinstall. Restore it so the check is repeatable.
    if status == 403 and (enrolled.get("error") or {}).get("code") == "DEVICE_REVOKED":
        print("test device was revoked by an earlier run; restoring it")
        request(args.base_url, "/v1/admin/devices/restore", {"deviceId": DEVICE_ID},
                headers={"X-STZB-Admin": args.admin_key})
        status, enrolled = request(args.base_url, "/v1/gate/enroll", {
            "code": args.code, "deviceId": DEVICE_ID, "deviceName": "restore-check"})
    print("enroll:", status, {k: enrolled.get(k) for k in ("ok", "season", "seasons")}
          if status == 200 else enrolled)
    if status != 200 or not enrolled.get("token"):
        problems.append("pass code no longer enrolls")
        token = ""
    else:
        token = enrolled["token"]

    if token:
        season = args.season or (enrolled.get("seasons") or [""])[0]
        status, session = request(args.base_url, "/v1/session",
                                  headers={"Authorization": "Bearer " + token})
        print("session:", status, {k: session.get(k) for k in
                                   ("kind", "season", "seasons", "role", "label")})
        if status != 200 or session.get("season") != season:
            problems.append("session did not resolve season %r" % season)

        quoted = urllib.request.quote(season)
        status, document = request(args.base_url, "/v1/mobile/snapshot?season=%s" % quoted,
                                   headers={"Authorization": "Bearer " + token})
        players = document.get("players") or {}
        print("snapshot:", status, "season=%r players=%s" % (document.get("season"), len(players)))
        if status != 200:
            problems.append("client cannot read its snapshot (HTTP %s)" % status)
        elif not players:
            problems.append("snapshot for season %r has no players" % season)

    status, devices = request(args.base_url, "/v1/admin/devices",
                              headers={"X-STZB-Admin": args.admin_key})
    match = [d for d in (devices.get("devices") or []) if d.get("deviceId") == DEVICE_ID]
    print("admin devices:", status, "test device found:", bool(match))
    if not match:
        problems.append("test device was not recorded")

    for device in match:
        status, result = request(args.base_url, "/v1/admin/devices/revoke",
                                 {"deviceId": DEVICE_ID, "reason": "restore-check"},
                                 headers={"X-STZB-Admin": args.admin_key})
        print("revoke test device:", status, result)
        if status != 200:
            problems.append("could not revoke the test device")

    if problems:
        print("PROBLEMS: " + "; ".join(problems))
        return 1
    print("OK: a client can enroll, read its season, and the test device is revoked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
