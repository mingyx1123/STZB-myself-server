"""Diagnose why the overlay showed no marching / no stationed armies.

Prints the monitor snapshot header, the observed area, and classifies the sample moves by geometry
(arrival in the future +起点≠终点) versus the state code the app currently trusts.
"""

import json
import re
import sys
import time
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()


def main():
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=3" % (BASE, ADMIN)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    entries = [e for e in (payload.get("entries") or []) if "capture-stop" in e.get("name", "")]
    if not entries:
        print("no capture-stop")
        return 1
    entry = entries[0]
    text = entry["text"]
    version = re.search(r"appVersion: (\S+)", text)
    print("file:", entry["name"], entry["size"], "B ver=", version.group(1) if version else "?")

    for header in ("== counts ==", "== monitor store =="):
        start = text.find(header)
        if start < 0:
            continue
        end = text.find("\n==", start + len(header))
        print("\n" + (text[start:end] if end > 0 else text[start:start + 1800]).strip()[:1800])

    block = text[text.find("== monitor store =="):]
    rows = re.findall(r"move team=(\d+) owner=(\S+)/(\S*) state=(\d+) from=(\S+) to=(\S+) arrive=(\d+)", block)
    print("\nparsed moves:", len(rows))
    now = int(time.time())
    buckets = {}
    for team, owner, union, state, frm, to, arrive in rows[:40]:
        future = int(arrive) > now
        moving = frm != to
        kind = "在途" if (future and moving) else "驻守/驻扎"
        buckets.setdefault((state, kind), []).append((team, owner, frm, to, arrive))
    print("classification of the first 40 moves (state, geometry-kind) -> count:")
    for key, items in sorted(buckets.items()):
        print("  state=%-3s %-8s ×%d  e.g. %s %s→%s arrive=%s" % (
            key[0], key[1], len(items), items[0][1], items[0][2], items[0][3], items[0][4]))

    tile = text.find("== tile raw tuple ==")
    if tile >= 0:
        end = text.find("\n==", tile + 10)
        print("\n" + text[tile:end if end > 0 else tile + 1500].strip()[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
