"""Replay already-captured game bodies into the server.

The acceptance test for M1 needs no game, no emulator and no phone: the decoded packet files
that a running client already wrote to `capture_new/` are replayed over HTTP.

    py tools\\replay_capture.py --dry-run
    py tools\\replay_capture.py --limit 200
    py tools\\replay_capture.py --direct            # skip HTTP, write straight to the DB

Each file is one decoded game body. Its parent directory name is the message id in hex, which
is what selects the parser (0000000a personal reports / 0000005c alliance reports).
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from runtime_config import BASE_URL, require_server_token  # noqa: E402


def discover(root, limit=None, msg_ids=None):
    items = []
    for dirpath, _dirnames, filenames in os.walk(root):
        folder = os.path.basename(dirpath)
        try:
            msg_id = int(folder, 16)
        except ValueError:
            continue
        if msg_ids and msg_id not in msg_ids:
            continue
        for filename in sorted(filenames):
            if not filename.endswith(".json"):
                continue
            path = os.path.join(dirpath, filename)
            try:
                with open(path, encoding="utf-8") as handle:
                    payload = json.load(handle)
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            items.append({"msg_id": msg_id, "payload": payload,
                          "source": os.path.relpath(path, root)})
            if limit and len(items) >= limit:
                return items
    return items


def post_batch(url, token, season, items):
    body = json.dumps({"season": season, "items": items}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url.rstrip("/") + "/v1/ingest", data=body, method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise SystemExit("server rejected the batch: %s %s" % (error.code, error.read()[:400]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture-root", default=r"F:\code\STZB-Web\capture_new")
    parser.add_argument("--season", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch", type=int, default=50)
    parser.add_argument("--msg-ids", default="10,92", help="comma separated decimal ids")
    parser.add_argument("--url", default=BASE_URL)
    parser.add_argument("--token", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--direct", action="store_true", help="write to SQLite instead of HTTP")
    args = parser.parse_args()

    if not args.direct and not args.dry_run and not args.token:
        args.token = require_server_token()
    wanted = {int(part) for part in args.msg_ids.split(",") if part.strip()}
    items = discover(args.capture_root, args.limit or None, wanted)
    print("capture files found: %d (msg ids %s)" % (len(items), sorted(wanted)))
    if not items:
        print("nothing to replay; check --capture-root")
        return 1
    if args.dry_run:
        for item in items[:5]:
            print("  msg %-4d %-60s payload=%s"
                  % (item["msg_id"], item["source"], type(item["payload"]).__name__))
        print("dry run: %d files would be sent" % len(items))
        return 0

    totals = {"received": 0, "parsed": 0, "inserted": 0, "duplicate": 0, "failed": 0}
    if args.direct:
        from stzb_server import ingest, store
        conn = store.open_database()
        try:
            for start in range(0, len(items), args.batch):
                stats = ingest.ingest_payloads(conn, items[start:start + args.batch], args.season)
                for key in totals:
                    totals[key] += stats.get(key, 0)
                print("  %d/%d inserted=%d duplicate=%d failed=%d"
                      % (min(start + args.batch, len(items)), len(items),
                         totals["inserted"], totals["duplicate"], totals["failed"]))
                for error in stats.get("errors") or []:
                    print("    ! " + error)
        finally:
            conn.close()
    else:
        for start in range(0, len(items), args.batch):
            stats = post_batch(args.url, args.token, args.season, items[start:start + args.batch])
            for key in totals:
                totals[key] += stats.get(key, 0)
            print("  %d/%d inserted=%d duplicate=%d failed=%d"
                  % (min(start + args.batch, len(items)), len(items),
                     totals["inserted"], totals["duplicate"], totals["failed"]))
            for error in stats.get("errors") or []:
                print("    ! " + error)
    print("done:", totals)
    return 0 if totals["inserted"] or totals["duplicate"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
