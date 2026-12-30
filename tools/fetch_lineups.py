"""Fetch this season's lineup data from the query service the owner already pays for.

The service has no bulk export, so this walks it the polite way: one `/candidates` request for the
player index, then one `/team-detail` request per player, at a fixed delay, resumable, and it stops
on rate limiting instead of hammering. It only reads what the page itself reads with the same token.

    py tools\\fetch_lineups.py --dry-run
    py tools\\fetch_lineups.py --max 20          # a small first pass
    py tools\\fetch_lineups.py                   # the whole season (about 20 minutes at 2.5s)

Output: data/lineups/<server>/index.json plus one <player>.json per player, then all-teams.json.
Re-running skips players that already have a file, so an interrupted run continues where it stopped.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INVALID_NAME_CHARS = '<>:"/\\|?*'


def safe_name(name):
    """File name for a player: Windows forbids <>:"/\\|?* (one player is literally 尖刀|狴狄)."""
    cleaned = "".join("_" if ch in INVALID_NAME_CHARS or ord(ch) < 32 else ch for ch in str(name))
    return cleaned.strip(" .") or "player"


DEFAULT_BASE = "https://chaxun.xn--7fr15a29og0zcfd.cn"
TOKEN_ENV = "STZB_QUERY_TOKEN"
TOKEN_FILE = os.path.join(ROOT, "data", "query_token.txt")
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


def mask(token):
    return (token[:6] + "..." + token[-4:]) if len(token) > 12 else "***"


def load_token(given):
    if given:
        return given.strip()
    from_env = (os.environ.get(TOKEN_ENV) or "").strip()
    if from_env:
        return from_env
    if os.path.isfile(TOKEN_FILE):
        with open(TOKEN_FILE, encoding="utf-8") as handle:
            return handle.read().strip()
    return ""


def get(base, token, path, params, timeout=60):
    """One GET. Returns (status, parsed JSON or None, retry-after seconds or 0)."""
    query = dict(params)
    query["token"] = token
    url = base.rstrip("/") + path + "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                  "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8")), 0
    except urllib.error.HTTPError as error:
        retry_after = 0
        try:
            retry_after = int(error.headers.get("Retry-After") or 0)
        except (TypeError, ValueError):
            retry_after = 0
        return error.code, None, retry_after
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        print("    ! 请求失败：%s" % error)
        return 0, None, 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--token", default="", help="查询服务的 token（也可放 data/query_token.txt）")
    parser.add_argument("--base-url", default=DEFAULT_BASE)
    parser.add_argument("--delay", type=float, default=2.5, help="每个玩家之间的等待秒数")
    parser.add_argument("--limit", type=int, default=200, help="每个玩家最多返回几支队伍")
    parser.add_argument("--max", type=int, default=0, help="本次最多抓多少玩家（0 = 全部）")
    parser.add_argument("--out", default=os.path.join(ROOT, "data", "lineups"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = load_token(args.token)
    if not token:
        raise SystemExit("没有 token：用 --token，或写进 %s / 环境变量 %s" % (TOKEN_FILE, TOKEN_ENV))

    api = "/api/public"
    print("token   :", mask(token))
    print("服务    :", args.base_url)
    status, index, retry = get(args.base_url, token, api + "/candidates", {"stats_schema": 3})
    if status != 200 or not isinstance(index, dict):
        raise SystemExit("拿不到球员索引（HTTP %s）%s" % (status, "，被限速了" if status == 429 else ""))
    players = [name for name in index.get("players") or [] if isinstance(name, str) and name.strip()]
    server = index.get("server_name") or "unknown"
    print("赛季    :", server, "| 玩家", len(players), "| 通用武将", len(index.get("generals") or []),
          "| 数据版本", str(index.get("data_version"))[:12])
    print("数据更新:", time.strftime("%Y-%m-%d %H:%M", time.localtime(index.get("updated_at") or 0)))

    directory = os.path.join(args.out, str(server))
    if args.dry_run:
        print("dry run：会抓 %d 个玩家，预计 %.0f 分钟，输出到 %s"
              % (len(players), len(players) * args.delay / 60, directory))
        return 0

    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "index.json"), "w", encoding="utf-8") as handle:
        json.dump(index, handle, ensure_ascii=False, indent=1)

    todo = players[:args.max] if args.max else players
    started = time.time()
    fetched = skipped = teams = 0
    for position, name in enumerate(todo, 1):
        path = os.path.join(directory, "%s.json" % safe_name(name))
        if os.path.isfile(path):
            skipped += 1
            continue
        status, payload, retry = get(args.base_url, token, api + "/team-detail",
                                     {"player": name, "player_exact": "true", "limit": args.limit})
        if status == 429:
            wait = retry or max(30, args.delay * 4)
            print("  被限速，等 %d 秒…" % wait)
            time.sleep(wait)
            continue
        if status != 200 or not isinstance(payload, list):
            print("  %-14s 跳过（HTTP %s）" % (name, status))
            time.sleep(args.delay)
            continue
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        fetched += 1
        teams += len(payload)
        if position % 10 == 0 or position == len(todo):
            elapsed = time.time() - started
            print("  %d/%d  %s：%d 支队伍（累计 %d 人 / %d 支，%.0f 秒）"
                  % (position, len(todo), name, len(payload), fetched, teams, elapsed))
        time.sleep(args.delay)

    # One merged file, so the importer and the UI work with a single document.
    merged = []
    for entry in sorted(os.listdir(directory)):
        if not entry.endswith(".json") or entry in ("index.json", "all-teams.json"):
            continue
        try:
            with open(os.path.join(directory, entry), encoding="utf-8") as handle:
                merged.extend(json.load(handle))
        except (OSError, ValueError):
            continue
    with open(os.path.join(directory, "all-teams.json"), "w", encoding="utf-8") as handle:
        json.dump({"server_name": server, "fetched_at": int(time.time()), "teams": merged},
                  handle, ensure_ascii=False)

    print()
    print("完成：新增 %d 人 / %d 支队伍，跳过已有 %d 人，合并文件 %d 支" % (fetched, teams, skipped, len(merged)))
    print("目录：", directory)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
