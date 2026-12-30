"""Audit pass capacity against the memberships actually granted."""

import json
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()
HEADERS = {"X-STZB-Admin": ADMIN}


def get(path):
    request = urllib.request.Request(BASE + path, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


passes = get("/v1/admin/passes")["passes"]
devices = get("/v1/admin/devices")["devices"]

print("passes:")
for item in passes:
    print("  %-16s season=%-12s used=%s/%s revoked=%s label=%s" % (
        item["code"] or "(no code)", item["season"], item["used"], item["capacity"],
        item["revoked"], item["label"]))

print("\ndevice memberships by season:")
members = {}
for device in devices:
    for season in device["seasons"]:
        members.setdefault(season, []).append((device["deviceId"], device["revoked"]))
for season, entries in sorted(members.items()):
    print("  %-12s %s" % (season, entries))

print("\nconsistency check (used vs distinct live devices per season):")
for item in passes:
    season = item["season"]
    live = [d for d, revoked in members.get(season, []) if not revoked]
    print("  %-12s used=%s, live devices=%s %s" % (
        season, item["used"], len(live),
        "OK" if int(item["used"]) == len(live) else "MISMATCH"))
