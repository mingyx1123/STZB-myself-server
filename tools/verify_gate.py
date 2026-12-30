"""Verify the client contract before any Android SDK is installed.

This script speaks to the server exactly the way `SnapshotClient.kt` will: the same paths, the
same headers, the same JSON field names. If it passes, the Kotlin implementation has nothing
left to discover except Android plumbing (permissions, Keystore, overlay).

    py tools\\verify_gate.py --base-url http://127.0.0.1:8790 --code <code>
    py tools\\verify_gate.py --base-url http://39.106.188.50:8790 --code <code> --admin-key <key>

Exit code 0 = every check passed.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    print("  [%s] %-46s %s" % ("PASS" if ok else "FAIL", name, detail))
    return ok


def call(base, path, body=None, token=None, etag=None, timeout=60):
    """Same shape as the Kotlin client: JSON body, Bearer token, optional If-None-Match."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if etag:
        headers["If-None-Match"] = etag
    request = urllib.request.Request(
        base.rstrip("/") + path, data=data, headers=headers,
        method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()
    except (urllib.error.URLError, OSError) as error:
        return 0, {}, str(error).encode("utf-8")


def as_json(raw):
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


# The exact keys SnapshotParser.kt reads. A rename on either side breaks the phone silently.
PLAYER_KEYS = {"union", "lastSeen", "teams"}
TEAM_KEYS = {"heroes", "skills", "red", "avgLevel", "games", "win", "draw", "lose", "winRate"}
HERO_KEYS = {"id", "name", "level", "star"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8790")
    parser.add_argument("--code", required=True, help="invite code")
    parser.add_argument("--admin-key", default="", help="needed for rotate/revoke checks")
    parser.add_argument("--device-name", default="verify-gate")
    parser.add_argument("--season", default="")
    parser.add_argument("--require-players", action="store_true",
                        help="fail when the snapshot has no players (needs imported battles)")
    args = parser.parse_args()
    base = args.base_url

    print("verifying %s" % base)

    # 1 — reachable
    status, _headers, raw = call(base, "/v1/health")
    health = as_json(raw) or {}
    if not check("服务可达 /v1/health", status == 200 and health.get("ok"),
                 "battles=%s players=%s" % (health.get("battles"), health.get("players"))):
        print("\n服务端没起来，后面的检查跳过。")
        return 2

    # 2 — wrong invite code is rejected
    status, _h, raw = call(base, "/v1/gate/enroll",
                           {"code": "definitely-not-the-code", "deviceName": args.device_name})
    payload = as_json(raw) or {}
    check("错误邀请码被拒 (403 INVITE_INVALID)",
          status == 403 and payload.get("error", {}).get("code") == "INVITE_INVALID",
          "status=%s" % status)

    # 3 — correct invite code yields a device token
    status, _h, raw = call(base, "/v1/gate/enroll",
                           {"code": args.code, "deviceName": args.device_name})
    payload = as_json(raw) or {}
    token = payload.get("token") or ""
    device_id = payload.get("deviceId") or ""
    if not check("邀请码换取设备令牌", status == 200 and token.startswith("stg_") and device_id,
                 "deviceId=%s token=%s…" % (device_id, token[:12])):
        return 1

    # 4 — verify returns the same device
    status, _h, raw = call(base, "/v1/gate/verify", {"token": token})
    payload = as_json(raw) or {}
    check("verify 返回同一设备", status == 200 and payload.get("deviceId") == device_id,
          "label=%s" % payload.get("label"))

    # 5 — data endpoints refuse anonymous access
    status, _h, _raw = call(base, "/v1/mobile/snapshot")
    check("无令牌拉快照被拒 (401)", status == 401, "status=%s" % status)

    # 6 — snapshot with the device token
    query = ("?season=" + args.season) if args.season else ""
    status, headers, raw = call(base, "/v1/mobile/snapshot" + query, token=token)
    document = as_json(raw) or {}
    etag = headers.get("ETag") or headers.get("Etag") or ""
    check("设备令牌可拉快照", status == 200 and document.get("ok"),
          "%.1f KB" % (len(raw) / 1024.0))
    check("响应带 ETag（304 依赖它）", bool(etag), etag[:16])
    check("响应头 Cache-Control: no-store",
          "no-store" in (headers.get("Cache-Control") or ""),
          headers.get("Cache-Control") or "-")
    check("快照含 generatedAt / playerCount",
          isinstance(document.get("generatedAt"), int) and isinstance(document.get("playerCount"), int),
          "players=%s" % document.get("playerCount"))

    # 7 — field names must match what the Kotlin parser reads
    players = document.get("players") or {}
    if args.require_players and not players:
        check("快照里有玩家（--require-players）", False, "空快照，先导入战报")
    elif players:
        name = next(iter(players))
        player = players[name]
        check("玩家字段名与 Kotlin 一致", PLAYER_KEYS <= set(player),
              "缺 %s" % (PLAYER_KEYS - set(player)) if not PLAYER_KEYS <= set(player) else "ok")
        teams = player.get("teams") or []
        if teams:
            team = teams[0]
            check("队伍字段名与 Kotlin 一致", TEAM_KEYS <= set(team),
                  "缺 %s" % (TEAM_KEYS - set(team)) if not TEAM_KEYS <= set(team) else "ok")
            heroes = team.get("heroes") or []
            if heroes:
                check("武将字段名与 Kotlin 一致", HERO_KEYS <= set(heroes[0]),
                      "缺 %s" % (HERO_KEYS - set(heroes[0])) if not HERO_KEYS <= set(heroes[0]) else "ok")
            check("战法是二维数组（每将一组）",
                  isinstance(team.get("skills"), list) and all(isinstance(s, list) for s in team["skills"]),
                  "%d 组" % len(team.get("skills") or []))
            check("winRate 可为 null（无样本）",
                  team.get("winRate") is None or isinstance(team.get("winRate"), (int, float)),
                  str(team.get("winRate")))
            print("       样例玩家 %s：%s" % (
                name, " / ".join("%s(%dlv %d红)" % (h.get("name"), h.get("level"), h.get("star"))
                                 for h in heroes)))
    else:
        print("  [SKIP] 快照为空，字段名校验跳过（导入战报后再跑一次）")

    # 8 — conditional GET must be a 304 with no body
    status, _h, raw = call(base, "/v1/mobile/snapshot" + query, token=token, etag=etag)
    check("If-None-Match 命中返回 304 且无正文", status == 304 and len(raw) == 0,
          "status=%s bytes=%d" % (status, len(raw)))

    # 9 — revoke this device, both verify and data access must fail
    if args.admin_key:
        status, _h, raw = call(base, "/v1/gate/revoke",
                               {"adminKey": args.admin_key, "deviceId": device_id})
        revoked = status == 200 and (as_json(raw) or {}).get("ok")
        check("管理员可吊销设备", revoked, "status=%s" % status)
        status, _h, _raw = call(base, "/v1/gate/verify", {"token": token})
        check("被吊销后 verify 失败 (401)", status == 401, "status=%s" % status)
        status, _h, _raw = call(base, "/v1/mobile/snapshot" + query, token=token)
        check("被吊销后拉快照失败 (401)", status == 401, "status=%s" % status)
    else:
        print("  [SKIP] 未提供 --admin-key，吊销相关检查跳过")

    passed = sum(1 for _n, ok, _d in CHECKS if ok)
    failed = [name for name, ok, _d in CHECKS if not ok]
    print("\n%d/%d 项通过" % (passed, len(CHECKS)))
    if failed:
        print("未通过：")
        for name in failed:
            print("  - " + name)
        return 1
    print("契约与 Kotlin 客户端一致，可以开始构建 APK。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
