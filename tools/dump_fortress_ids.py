"""Dump the payload preview of the four ids that appeared together when the fortress was tapped."""

import json
import re
import sys
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()
TARGETS = ["2121", "2125", "6327", "6053", "949", "90005", "2105", "6314"]


def main():
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=2" % (BASE, ADMIN)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    entries = [e for e in (payload.get("entries") or []) if "capture-stop" in e.get("name", "")]
    text = entries[0]["text"]
    print("file:", entries[0]["name"])

    blocks = text.split("-- packet ")
    for block in blocks[1:]:
        lines = block.splitlines()
        msg_id = next((l.split("=", 1)[1].strip() for l in lines if l.startswith("msg_id=")), "")
        if msg_id not in TARGETS:
            continue
        preview = next((l for l in lines if l.startswith("preview=")), "")
        raw = next((l for l in lines if l.startswith("raw_hex_prefix=")), "")
        stream = next((l for l in lines if l.startswith("stream=")), "")
        print("\n=== msg_id %s  (%s) ===" % (msg_id, stream.split("=", 1)[-1]))
        print(preview[:1200])
        print(raw[:260])
    return 0


if __name__ == "__main__":
    sys.exit(main())
