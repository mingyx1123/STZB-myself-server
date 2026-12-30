"""Smoke-test the web UI skeleton: page, season list, battles, snapshot and counters via admin header."""

import json
import urllib.error
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()
HEADERS = {"X-STZB-Admin": ADMIN}


def get(path, headers=None):
    request = urllib.request.Request(BASE + path, headers=headers or HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            ctype = response.headers.get("Content-Type", "")
            if ctype.startswith("text/html"):
                return response.status, raw.decode("utf-8", "replace")
            return response.status, json.loads(raw.decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")[:160]


def main():
    status, html = get("/web")
    print("page /web ->", status, len(html), "bytes | 四个 tab:",
          all(token in html for token in ("战报", "阵容", "克制", "档案")))
    assert status == 200

    status, seasons = get("/v1/web/seasons")
    print("seasons ->", status, json.dumps(seasons, ensure_ascii=False)[:160])
    assert status == 200 and seasons.get("seasons")

    season = seasons["seasons"][0]["season"]
    status, battles = get("/v1/web/battles?season=%s&limit=3" % urllib.request.quote(season))
    print("battles ->", status, "count", (battles or {}).get("count"))
    if (battles or {}).get("battles"):
        first = battles["battles"][0]
        print("   sample:", first["atkName"], "vs", first["defName"],
              "| heroes", first["atkHeroes"][:3], "| union", first["atkUnion"])

    status, snap = get("/v1/mobile/snapshot?season=" + urllib.request.quote(season))
    print("snapshot ->", status, "players", (snap or {}).get("playerCount"))

    status, counters = get("/v1/web/counters?season=%s&min=2" % urllib.request.quote(season))
    print("counters ->", status, "pairs", len((counters or {}).get("pairs") or []))

    status, _ = get("/v1/web/seasons", headers={"X-STZB-Admin": "wrong"})
    print("wrong key ->", status)
    assert status == 401

    print("ALL PASS")


if __name__ == "__main__":
    main()
