"""Print the newest diagnostics uploads from the server.

Used instead of asking the phone for a screenshot: the app pushes its capture digest here
(world-scene msg_id mix, monitor-store state, DB row counts, recent packet previews).
"""

import json
import sys
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()


def main(limit=3, contains=None):
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=%d" % (BASE, ADMIN, max(1, limit))
    with urllib.request.urlopen(url, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    entries = payload.get("entries") or []
    print("uploads: %d" % len(entries))
    shown = 0
    for entry in entries:
        text = entry.get("text") or ""
        if contains and contains not in text:
            continue
        shown += 1
        print("=" * 78)
        print("%s  (%d bytes)" % (entry.get("name"), entry.get("size") or 0))
        print("-" * 78)
        print(text)
        if shown >= limit:
            break
    if shown == 0:
        print("no upload matched")
        return 1
    return 0


if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    contains = sys.argv[2] if len(sys.argv) > 2 else None
    sys.exit(main(limit, contains))
