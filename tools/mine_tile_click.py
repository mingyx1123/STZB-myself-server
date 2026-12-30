"""Read the newest capture-stop diagnostic and mine it for the tile-click experiment.

Prints the msg_id distribution, the monitor-store header and the timestamped packet-log tail, so the
few seconds around the tap can be inspected for a new or unusual msg_id.
"""

import json
import re
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()


def newest(limit=4):
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=%d" % (BASE, ADMIN, limit)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return [entry for entry in (payload.get("entries") or []) if "capture-stop" in entry.get("name", "")]


def section(text, header):
    start = text.find(header)
    if start < 0:
        return ""
    end = text.find("\n==", start + len(header))
    return text[start:] if end < 0 else text[start:end]


def main():
    entries = newest()
    if not entries:
        print("no capture-stop upload yet")
        return
    text = entries[0]["text"]
    print("file:", entries[0]["name"], entries[0]["size"], "B")
    for header in ("== counts ==", "== recent msg_id distribution ==", "== monitor store =="):
        body = section(text, header)
        if body:
            print("\n" + body.strip()[:1200])

    tail = section(text, "== packet log tail ==")
    print("\n== packet log tail (last lines) ==")
    lines = [line for line in tail.splitlines() if line.strip()]
    for line in lines[-45:]:
        print(" ", line[:200])

    # Which msg_ids show up in the tail, and how often — a tile-detail request should spike here.
    counts = {}
    for line in lines:
        match = re.search(r"STZB包\s+(\S+)", line)
        if match:
            counts[match.group(1)] = counts.get(match.group(1), 0) + 1
    print("\nmsg_id burst in tail:", sorted(counts.items(), key=lambda kv: -kv[1]))


if __name__ == "__main__":
    main()
