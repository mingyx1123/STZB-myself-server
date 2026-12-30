"""Print the preview of specific msg_ids from the newest capture-stop diagnostic.

The tile-click experiment produced a handful of rare message ids; only their payloads can tell
whether one of them is the tile-detail response.
"""

import json
import sys
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()
INTEREST = ("6314", "6317", "6326", "2407", "748", "2105", "98888", "99991", "711", "724", "725", "45110", "5026")


def main():
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=3" % (BASE, ADMIN)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    entries = [e for e in (payload.get("entries") or []) if "capture-stop" in e.get("name", "")]
    if not entries:
        print("no capture-stop upload")
        return 1
    text = entries[0]["text"]
    print("file:", entries[0]["name"], entries[0]["size"], "B")
    print("scanned for:", ", ".join(INTEREST))

    blocks = text.split("-- packet ")
    seen = set()
    for block in blocks[1:]:
        lines = block.splitlines()
        msg_id = next((line.split("=", 1)[1].strip() for line in lines if line.startswith("msg_id=")), "")
        if msg_id not in INTEREST or msg_id in seen:
            continue
        seen.add(msg_id)
        preview = next((line for line in lines if line.startswith("preview=")), "")
        raw = next((line for line in lines if line.startswith("raw_hex_prefix=")), "")
        print("\n=== msg_id %s ===" % msg_id)
        print(preview[:900])
        print(raw[:200])
    missing = [m for m in INTEREST if m not in seen]
    if missing:
        print("\nnot in the 80-packet preview window:", ", ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
