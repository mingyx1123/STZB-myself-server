"""Verify season isolation against the deployed server.

Checks that (a) the snapshot still resolves to the unlabelled bucket that holds today's data, and
(b) asking for a season that does not exist returns an empty document instead of borrowing rows.
"""

import json
import urllib.request

from runtime_config import BASE_URL, require_server_token

BASE = BASE_URL
TOKEN = require_server_token()


def get(path):
    request = urllib.request.Request(BASE + path, headers={"Authorization": "Bearer " + TOKEN})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def main():
    status, snap = get("/v1/mobile/snapshot")
    print("default snapshot: HTTP %s season=%r players=%s" % (status, snap.get("season"), snap.get("playerCount")))
    assert snap.get("playerCount", 0) > 0, "default season lost all players"

    status, other = get("/v1/mobile/snapshot?season=S_NOT_EXIST")
    print("unknown season:   HTTP %s season=%r players=%s" % (status, other.get("season"), other.get("playerCount")))
    assert other.get("playerCount") == 0, "unknown season borrowed rows from another season"

    status, counters = get("/v1/web/counters?min=2")
    print("counters(min=2):  HTTP %s season=%r counted=%s pairs=%s"
          % (status, counters.get("season"), counters.get("countedBattles"), len(counters.get("pairs") or [])))

    status, health = get("/v1/health")
    print("health:", health)
    print("ALL PASS")


if __name__ == "__main__":
    main()
