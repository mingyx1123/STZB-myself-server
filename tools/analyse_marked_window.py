"""Slice the packet timeline between the two overlay MARK presses.

Fix: the marker stores epoch milliseconds while the timeline stores time-of-day stamps, so the mark
values are converted through localtime before any comparison.
"""

import json
import re
import sys
import time
import urllib.request

from runtime_config import BASE_URL, require_admin_key

BASE = BASE_URL
ADMIN = require_admin_key()


def load(limit=3):
    url = "%s/v1/admin/client-logs?adminKey=%s&limit=%d" % (BASE, ADMIN, limit)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return [e for e in (payload.get("entries") or []) if "capture-stop" in e.get("name", "")]


def timeline(text):
    match = re.search(r"== packet timeline \(newest first\) ==\n(.*?)\n==", text, re.S)
    rows = []
    if not match:
        return rows
    for line in match.group(1).splitlines():
        parts = line.strip().split(" ")
        if len(parts) == 2 and ":" in parts[0]:
            rows.append((parts[0], parts[1]))
    return rows


def to_ms(stamp):
    hh, mm, rest = stamp.split(":")
    ss, _, frac = rest.partition(".")
    return ((int(hh) * 3600 + int(mm) * 60 + int(ss)) * 1000) + int((frac or "0").ljust(3, "0")[:3])


def epoch_to_ms(epoch_ms):
    return to_ms(time.strftime("%H:%M:%S", time.localtime(epoch_ms / 1000.0))) + (int(epoch_ms) % 1000)


def fmt(ms):
    return time.strftime("%H:%M:%S", time.localtime(ms / 1000)) + ".%03d" % (ms % 1000)


def marks(text):
    return sorted({int(m.group(1)) for m in re.finditer(r"MARK epochMs=(\d+)", text)})


def main():
    entries = load()
    if not entries:
        print("no capture-stop upload")
        return 1
    entry = entries[0]
    text = entry["text"]
    version = re.search(r"appVersion: (\S+)", text)
    print("file:", entry["name"], entry["size"], "B", "appVersion:", version.group(1) if version else "?")

    rows = timeline(text)
    print("timeline rows:", len(rows), "| MARK lines:", text.count("MARK"))
    if not rows:
        return 1
    print("span %.1fs (%s .. %s)" % ((to_ms(rows[0][0]) - to_ms(rows[-1][0])) / 1000.0, rows[-1][0], rows[0][0]))

    mark_ms = [epoch_to_ms(m) for m in marks(text)]
    print("marks:", [fmt(m) for m in mark_ms])
    if not mark_ms:
        print("no MARK found")
        return 0

    if len(mark_ms) >= 2:
        start, end = mark_ms[0], mark_ms[-1]
        inside = [(s, m) for s, m in rows if start <= to_ms(s) <= end]
        before = [(s, m) for s, m in rows if to_ms(s) < start]
        print("\nwindow %s .. %s (%d ms) -> %d packets" % (fmt(start), fmt(end), end - start, len(inside)))
        for stamp, msg_id in inside:
            print("  %s %s" % (stamp, msg_id))
        before_ids = {m for _, m in before}
        inside_ids = {m for _, m in inside}
        print("\nids inside but never before:", sorted(inside_ids - before_ids) or "(none)")
        print("ids inside:", sorted(inside_ids) or "(none)")
    else:
        mark = mark_ms[0]
        near = [(s, m) for s, m in rows if abs(to_ms(s) - mark) <= 4000]
        print("\nonly one mark; ±4s around it -> %d packets" % len(near))
        for stamp, msg_id in near:
            print("  %s %s" % (stamp, msg_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
