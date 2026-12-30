"""Show when each rare msg_id appears, with its neighbours, to spot a fortress-tap response."""

import json
import re
import sys
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()
RARE = ["261", "262", "949", "2121", "2125", "3758", "4979", "6053", "6327", "2105", "6314", "6317", "724", "725", "100", "103", "135", "142", "143", "21"]


def main():
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=2" % (BASE, ADMIN)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    entries = [e for e in (payload.get("entries") or []) if "capture-stop" in e.get("name", "")]
    if not entries:
        print("no capture-stop")
        return 1
    entry = entries[0]
    text = entry["text"]
    print("file:", entry["name"], entry["size"], "B")

    match = re.search(r"== packet timeline \(newest first\) ==\n(.*?)\n==", text, re.S)
    rows = []
    if match:
        for line in match.group(1).splitlines():
            parts = line.strip().split(" ")
            if len(parts) == 2 and ":" in parts[0]:
                rows.append((parts[0], parts[1]))
    print("timeline rows:", len(rows))
    if not rows:
        return 1
    print("span: %s .. %s" % (rows[-1][0], rows[0][0]))

    print("\n== per-rare-id occurrence times ==")
    for msg_id in RARE:
        hits = [stamp for stamp, mid in rows if mid == msg_id]
        if hits:
            print("  %-6s ×%-3d %s" % (msg_id, len(hits), ", ".join(hits[:8])))

    print("\n== neighbourhood of the first occurrence of each rare id ==")
    seen = set()
    for index, (stamp, msg_id) in enumerate(rows):
        if msg_id not in RARE or msg_id in seen:
            continue
        seen.add(msg_id)
        print("\n--- first %s at %s (timeline index %d) ---" % (msg_id, stamp, index))
        for offset in range(max(0, index - 3), min(len(rows), index + 4)):
            mark = ">>" if offset == index else "  "
            print(" %s %s %s" % (mark, rows[offset][0], rows[offset][1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
