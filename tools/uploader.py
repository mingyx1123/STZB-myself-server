"""PC upload client: watch a client's `capture_new/` tree and push new decoded bodies.

It uploads what the client already wrote — the decoded JSON body plus the message id taken from
the folder name (`0000000a` / `0000005c`). It never parses business fields: the server does that.

Progress is remembered in a state file so a restart does not re-send everything; the server
de-duplicates by `battle_id` anyway, so a re-send is harmless but wasteful.

    py tools\\uploader.py --once                 # one pass, then exit
    py tools\\uploader.py --once --limit 50
    py tools\\uploader.py --interval 60          # keep watching
    py tools\\uploader.py --dry-run              # list what is new
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from runtime_config import BASE_URL, require_server_token  # noqa: E402

DEFAULT_ROOT = r"F:\code\STZB-Web\capture_new"
DEFAULT_STATE = os.path.join(ROOT, "data", "upload_state.json")
DEFAULT_MSG_IDS = (10, 92)


def load_state(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            return set(data)
    except (OSError, ValueError):
        pass
    return set()


def save_state(path, state):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(sorted(state)[-20000:], handle, ensure_ascii=False)


def discover(root, msg_ids, seen, limit=None):
    """Yield new (path, msg_id, payload) for capture files not yet uploaded."""
    found = []
    for dirpath, _dirnames, filenames in os.walk(root):
        folder = os.path.basename(dirpath)
        try:
            msg_id = int(folder, 16)
        except ValueError:
            continue
        if msg_id not in msg_ids:
            continue
        for filename in sorted(filenames):
            if not filename.endswith(".json"):
                continue
            path = os.path.join(dirpath, filename)
            if path in seen:
                continue
            try:
                with open(path, encoding="utf-8") as handle:
                    payload = json.load(handle)
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            found.append((path, msg_id, payload))
            if limit and len(found) >= limit:
                return found
    return found


def post(url, token, season, items):
    body = json.dumps({"season": season, "items": items}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url.rstrip("/") + "/v1/ingest", data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))


def one_pass(args, state):
    found = discover(args.capture_root, args.msg_ids, state, args.limit or None)
    if not found:
        print("  nothing new")
        return 0, 0
    print("  new files: %d" % len(found))
    if args.dry_run:
        for path, msg_id, _payload in found[:5]:
            print("    msg %-4d %s" % (msg_id, os.path.basename(path)))
        return 0, 0
    inserted = sent = 0
    for start in range(0, len(found), args.batch):
        chunk = found[start:start + args.batch]
        items = [{"msg_id": msg_id, "payload": payload,
                  "source": os.path.basename(path)} for path, msg_id, payload in chunk]
        try:
            stats = post(args.url, args.token, args.season, items)
        except urllib.error.HTTPError as error:
            body = error.read()[:300].decode("utf-8", "replace")
            print("  server rejected batch: %s %s" % (error.code, body))
            break
        except (urllib.error.URLError, OSError) as error:
            print("  cannot reach server: %s" % error)
            break
        inserted += stats.get("inserted", 0)
        sent += len(chunk)
        print("    %d/%d  parsed=%d inserted=%d duplicate=%d failed=%d"
              % (min(start + args.batch, len(found)), len(found), stats.get("parsed", 0),
                 stats.get("inserted", 0), stats.get("duplicate", 0), stats.get("failed", 0)))
        for path, _msg_id, _payload in chunk:
            state.add(path)
    save_state(args.state, state)
    return sent, inserted


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture-root", default=DEFAULT_ROOT)
    parser.add_argument("--state", default=DEFAULT_STATE)
    parser.add_argument("--url", default=BASE_URL)
    parser.add_argument("--token", default="")
    parser.add_argument("--season", default="")
    parser.add_argument("--msg-ids", default="10,92")
    parser.add_argument("--batch", type=int, default=40)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--interval", type=int, default=0, help="seconds between passes; 0 = once")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.dry_run and not args.token:
        args.token = require_server_token()
    args.msg_ids = {int(part) for part in args.msg_ids.split(",") if part.strip()}
    if not os.path.isdir(args.capture_root):
        print("capture root not found:", args.capture_root)
        return 2
    state = load_state(args.state)
    print("uploader -> %s  root=%s  known=%d  interval=%s"
          % (args.url, args.capture_root, len(state), args.interval or "once"))
    while True:
        sent, inserted = one_pass(args, state)
        print("pass done: sent=%d inserted=%d" % (sent, inserted))
        if args.once or args.interval <= 0 or args.dry_run:
            return 0
        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
