"""Check that the pass code is now listed by the admin API."""

import json
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()

with urllib.request.urlopen(
    BASE + "/v1/admin/passes?adminKey=" + urllib.request.quote(ADMIN), timeout=30
) as response:
    payload = json.loads(response.read().decode("utf-8"))

for item in payload.get("passes") or []:
    print("season=%-12s code=%-16s label=%-10s used=%s/%s revoked=%s" % (
        item.get("season"), item.get("code") or "(empty)", item.get("label"),
        item.get("used"), item.get("capacity"), item.get("revoked")))

assert payload.get("passes"), "no passes"
assert any(item.get("code") for item in payload["passes"]), "no pass exposes its code"
print("ALL PASS")
