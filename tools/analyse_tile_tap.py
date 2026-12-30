"""Locate the tile-tap messages by comparing the last seconds against the preceding baseline.

The diagnostics now carry a millisecond packet timeline. A tap should add a message id that is rare
in the quiet minutes before it but present right at the end, so the script prints:
  * a per-second histogram of the final 12 seconds,
  * ids that appear in the final window but never in the baseline window,
  * the raw final 40 entries.
"""

import json
import re
import sys
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()
FINAL_SECONDS = 6
BASELINE_SECONDS = 60


def load(limit=4):
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=%d" % (BASE, ADMIN, limit)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return [e for e in (payload.get("entries") or []) if "capture-stop" in e.get("name", "")]


def parse_timeline(text):
    match = re.search(r"== packet timeline \(newest first\) ==\n(.*?)\n==", text, re.S)
    if not match:
        return []
    rows = []
    for line in match.group(1).splitlines():
        line = line.strip()
        if not line or line == "empty":
            continue
        parts = line.split(" ")
        if len(parts) != 2:
            continue
        stamp, msg_id = parts
        rows.append((stamp, msg_id))
    return rows


def seconds_of(stamp):
    hh, mm, rest = stamp.split(":")
    ss, _, ms = rest.partition(".")
    return int(hh) * 3600 + int(mm) * 60 + int(ss) + (int(ms or 0) / 1000.0)


def analyse(entry):
    text = entry["text"]
    rows = parse_timeline(text)
    print("=" * 78)
    print(entry["name"], entry["size"], "B", "timeline rows:", len(rows))
    if not rows:
        print("no timeline in this upload")
        return
    newest = seconds_of(rows[0][0])
    print("timeline spans %.1fs (newest %s)" % (newest - seconds_of(rows[-1][0]), rows[0][0]))

    buckets = {}
    for stamp, msg_id in rows:
        second = int(seconds_of(stamp))
        buckets.setdefault(second, []).append(msg_id)
    base = newest - BASELINE_SECONDS
    final = newest - FINAL_SECONDS

    baseline_ids = {m for stamp, m in rows if seconds_of(stamp) < final}
    final_rows = [(s, m) for s, m in rows if seconds_of(s) >= final]
    final_ids = {m for _, m in final_rows}

    print("\nfinal %ds ids: %s" % (FINAL_SECONDS, sorted(final_ids)))
    new_ids = sorted(final_ids - baseline_ids)
    print("ids only in the final window:", new_ids or "(none)")

    print("\nper-second (newest last 12s, oldest first):")
    for second in sorted(buckets)[-12:]:
        ids = buckets[second]
        summary = {}
        for msg_id in ids:
            summary[msg_id] = summary.get(msg_id, 0) + 1
        print("  %s  %s" % (
            __import__("time").strftime("%H:%M:%S", __import__("time").localtime(second)),
            ", ".join("%s×%d" % (k, v) for k, v in sorted(summary.items())),
        ))

    print("\nfinal 40 timeline entries (newest first):")
    for stamp, msg_id in final_rows[:40]:
        print("  %s %s" % (stamp, msg_id))


def main():
    entries = load()
    if not entries:
        print("no capture-stop upload")
        return 1
    for entry in entries[:2]:
        analyse(entry)
    return 0


if __name__ == "__main__":
    sys.exit(main())
