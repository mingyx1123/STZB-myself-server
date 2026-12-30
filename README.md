# stzb_server

The server side of the STZB toolchain — receive decoded game bodies, map every business field here,
store per-battle facts, and serve a compact snapshot to phones plus a counter matrix to the web.

The point of moving parsing to the server: a game update is fixed in one place instead of in the PC
client and the Android client at once.

## Layout

```
stzb_server/
    app.py            Flask routes (health / ingest / snapshot / counters / rebuild / session)
    auth.py           identity(): admin key, static token, or device token + season scope
    gate.py           season passes, device tokens, device accounts
    adminapi.py       pass/device management routes + the /admin page
    webapi.py         the /web analysis page
    ratelimit.py      failure backoff for the two doors that ask for a secret
    ingest.py         decoded payload in -> parsed battle rows out
    store.py          SQLite bootstrap + idempotent battle upsert
    lineup.py         lineup aggregation (partial-report merge, hero conflicts, per-team W-L-D)
    snapshot.py       the phone document + the counter matrix
    results.py        canonical result semantics (stzb_watcher's, not the old tool's)
    skills.py         skill id -> name + all_skill_info slot parser
    schema.sql        41 tables, exported from a fully migrated stzb_watcher database
    parser/           the battle parser, extracted from stzb_watcher (no external checkout needed)
        battle.py     parse_battle_0a / parse_battle_5c / parse_hero_info / upsert_battle
        fields.py     BATTLE_FIELDS (column <- payload key) + result and siege classifiers
        names.py      hero and skill name lookups
        data/         hero_names.csv (2,066) and skill_names.csv (6,572), trimmed and vendored
tools/
    deploy_to_vps.ps1      build a tarball, ship it, restart the service, test the backup
    ssh_run.ps1            run a local .sh on the server (strips the CRLF PowerShell appends)
    backup.sh              daily hot backup (cron 04:10), 30 kept, single self-contained file
    restore.sh             restore a backup; needs --dry-run or --yes, never guesses
    drill_restore.sh       the real drill: canary pass in, restore, canary must be gone
    tidy_backups.sh        drop stale WAL sidecars, prove a fresh backup is one file
    pull_backup.ps1        pull the newest backup off-site and check it against the live server
    abuse_drill.sh         prove on the running service that guessing costs time
    verify_after_restore.py  client-level smoke test: enroll -> session -> snapshot -> revoke
    verify_parser_deploy.sh  delete the old watcher dir, restart, ingest a battle, read it back
    build_parser_data.py     regenerate the vendored hero/skill name tables from a watcher checkout
    export_parity_corpus.py  freeze real captures + the reference parser's output into tests/data
    replay_capture.py      replay already-captured game bodies (no game, phone or emulator)
    fetch_lineups.py       pull the season's lineups from the purchased query service (low rate)
    import_lineups.py      turn that JSON into vendor_teams rows (idempotent, --dry-run)
    push_lineups.ps1       copy the JSON to the VPS and run the import in one step
    emulator_scroll.py     drive MuMu over ADB to scroll the 战报 list while the app captures
```

## 阵容数据（两个来源，别混）

| 来源 | 表 / 接口 | 内容 | 用途 |
|---|---|---|---|
| 我们自己抓的战报 | `battles_v2` → `/v1/mobile/snapshot` | 谁用过什么阵容、胜负平、胜率 | 悬浮窗认队伍、克制矩阵 |
| 买来的查询服务 | `vendor_teams` → `/v1/lineups` | 武将阵营/兵种/等级/红度、战法×2、宝物、队伍红度、完成度、交换比、武勋 | App 阵容页 |

```powershell
py tools\fetch_lineups.py --max 20        # 低频试跑（2.5 秒一个，断点续跑）
py tools\fetch_lineups.py                 # 全量（462 人约 20 分钟）
powershell -File tools\push_lineups.ps1   # scp + 导入线上库
```

`/v1/lineups?season=&player=&sort=exchange|battles|player&limit=` 按玩家分组返回，实测 694 支队伍
约 460 KB，客户端缓存整份（和快照同样的取舍）。


## 运维（备份 / 恢复 / 限速）

Every deploy runs a backup, so a broken backup path fails the deploy instead of being discovered
months later.

| 事情 | 命令 |
|---|---|
| 手动备份 | `/opt/stzb-server/tools/backup.sh` → `/opt/stzb-backups/stzb-YYYYMMDD-HHMM.db` |
| 只检查，不动服务 | `/opt/stzb-server/tools/restore.sh <backup> --dry-run` |
| 真恢复 | `/opt/stzb-server/tools/restore.sh <backup> --yes` |
| 完整演练（金丝雀） | `tools\ssh_run.ps1 -Script tools\drill_restore.sh` |
| 拉一份到本机并核对 | `tools\pull_backup.ps1` |
| 恢复后客户端自检 | `py tools\verify_after_restore.py --code <通行证> --admin-key <密钥>` |

`restore.sh` refuses to touch the live database unless told `--dry-run` or `--yes`. That is not
paranoia: on 2026-12-07 a CRLF mangled flag arrived as `--dry-run\r`, matched neither branch, and ran
a full restore. The guard is the fix; `tools\ssh_run.ps1` and the deploy script strip CRs for the same
reason.

The drill's canary is the point. A restore that copies bytes is not a restore; a restore that makes
the canary pass disappear, brings back the backup's pass count and leaves the service healthy is.

### 防滥用

- Pass codes are `STZB-` + 12 hex (48 bits). 8 hex was short enough that a script could grind out a
  useful fraction of the space. Older codes keep working, and input is forgiving (case, spaces, a
  missing dash).
- Five failed activations from one client *and* one device fingerprint → 60 s wait, doubling to
  30 min. A successful activation clears the record. The fingerprint is in the key because mobile
  carriers put many users behind one address and a shared-IP lockout would punish innocent phones.
- Five failed admin-key attempts from one address → 5 min wait, doubling to 1 h.
- Limits live in memory and reset when the service restarts — that is also how to clear a false
  lockout. Tunable via `STZB_ENROLL_FAIL_LIMIT` / `STZB_ADMIN_FAIL_LIMIT` and friends (see
  `config.py`).
- `X-Forwarded-For` is **not** trusted (`STZB_TRUST_FORWARDED=0`): the service is reached directly, so
  believing that header would let an attacker pick a fresh rate-limit bucket per request.

### 清理测试设备

演练和校验脚本每次都会留下一条 revoked 设备（`verify-gate` / `restore-check` / `abuse-ok`）。管理页
设备区有「清理已停用的测试设备」按钮，也可以直接调：

```bash
curl -sS -X POST http://39.106.188.50:8790/v1/admin/devices/purge \
  -H 'X-STZB-Admin: <密钥>' -H 'Content-Type: application/json' \
  -d '{"testOnly":true,"dryRun":true}'    # 先看会删哪几条；dryRun 默认就是 true
```

规则是硬的，不是提示：**在用设备删不了**（要先撤销）、**管理员设备删不了**（要先降级）、批量模式只认
已知的测试标签。删掉的是一条已撤销设备，同时也删掉了"这个指纹重装不许回来"这条限制——所以这个接口
不适合清理真实用户，清理真实身份请用「撤销」。


## Run

Secrets stay in the ignored local file `.env.local.ps1`; `.env.example` documents the required
variable names. Load the local values into the current PowerShell session before running server
admin tools:

```powershell
. .\.env.local.ps1
```

Then start the service locally:

```powershell
cd F:\code\stzb_server
$env:STZB_SERVER_TOKEN = 'your-token'
py -B -m stzb_server.app --port 8790
```

Replay what a client already captured into the database:

```powershell
py -B tools\replay_capture.py --dry-run                 # what would be sent
py -B tools\replay_capture.py --direct --limit 120      # straight to SQLite
py -B tools\replay_capture.py                           # over HTTP to a running server
```

## The parser, and how it is kept honest

`stzb_server/parser/` is the battle parser extracted from `stzb_watcher`, together with the two name
tables it needs. Nothing in this package reads outside itself at runtime, so a deploy ships a
self-contained server (the old deploy staged `realtime_writer.py`, `world_scene/` and 5 MB of CSVs
from the watcher checkout).

Three tests keep the extraction from drifting, in `tests/test_parser_parity.py`. Their real-capture
corpus stays in the ignored local directory `tests/data/parity/` because it contains player data;
those tests skip on a clean clone until an authorized developer regenerates or restores that corpus:

| Test | What it proves |
|---|---|
| `ReferenceParity.test_records_match_the_reference` | imports the original `realtime_writer` and compares every field of every local authorized capture |
| `ReferenceParity.test_upsert_writes_the_same_rows` | writes both parsers' records into two databases and compares `battles_v2`, `battle_heroes`, `attendance`, `wuxun_log`, `power_log` row by row |
| `GoldenCorpus.test_every_field_of_every_record` | compares against the ignored local `tests/data/parity/expected/` baseline |

```powershell
py -B -m unittest discover -s tests        # no network; parity tests skip without the local corpus
py -B tools\export_parity_corpus.py        # rebuild the local authorized corpus from the reference
py -B tools\build_parser_data.py           # regenerate hero/skill/equipment catalogs
```

`tools/build_parser_data.py` refuses to write a table that shrank, because "the new client has fewer
heroes" is almost never true and a silently truncated name table would show up as `武将100587` in
every lineup.

## API

| Route | Auth | Purpose |
|---|---|---|
| `GET /v1/health` | no | counts |
| `POST /v1/ingest` | Bearer | `{season, items:[{msg_id, payload}]}` |
| `GET /v1/mobile/snapshot` | Bearer | whole phone document, `ETag` / `304` |
| `GET /v1/web/counters?min=` | Bearer | lineup vs lineup win rates |
| `POST /v1/admin/rebuild` | Bearer | rebuild the snapshot now |
| `GET /v1/session` | Bearer / admin | who am I, which season, which seasons |
| `POST /v1/gate/enroll` | pass code | activation |
| `GET /admin`, `GET /web` | admin key header | management and analysis pages |

`msg_id` selects the parser: 10 (`0x0a`, personal reports) and 92 (`0x5c`, alliance reports)
have different payload shapes. Clients upload the **decoded body** (plain / zlib / XOR already
unwrapped), never raw bytes.

## Verified on real data (2026-12)

| Step | Result |
|---|---|
| Replay 414 captured bodies | 6,080 parsed → **1,510 inserted, 4,570 duplicates, 0 failed** |
| Parser parity vs the original | **131/131 records identical**, and identical DB rows in 5 tables |
| Deployed server without the watcher checkout | ingest `parsed=1 inserted=1`, heroes named, rows read back |
| Snapshot | **482 players / 270 KB**, ETag re-pull → `304, 0 bytes` |
| Skill names | 6,572 mapped, **0 unresolved** in the snapshot |
| Daily backup + real restore drill | canary pass gone after restore, counts match the backup |
| Abuse limits | 5 wrong pass codes → `429` with `Retry-After`; a locked fingerprint cannot use the real code |

## Deliberate choices

- **Result semantics follow stzb_watcher** (`0` draw, `2/6/12` defender win, `1/7/11`
  attacker win). The older local tool treated `0` as a defender win and `2/6` as draws, so its
  historical win rates are not comparable with this service's numbers.
- **Red level (红度) is stored** — `battle_heroes` had no `star` column; `store.ensure_schema`
  adds it, otherwise every lineup would show 0 red.
- **Schema completeness is asserted at startup** — the writer only inserts into columns that exist,
  so a missing column (e.g. `atk_name` in an under-migrated database) drops data silently.
  `ensure_schema` raises instead.
- **Lineups keep the local tool's three subtleties**: merge partial (2-hero) reports into the
  full team, take the max level/red per position, and resolve hero conflicts newest-first.
- **The parser keeps its quirks on purpose.** Extraction is not a refactor: the odd bits (`data[1]`
  for personal reports, the raw-value-then-typed overwrite in alliance reports, the bare
  `except: continue` per report) are what the verified implementation did, so they stayed.

## Known gaps

1. The counter matrix default threshold is 5 games, which needs a full alliance-season dataset;
   with a few hundred battles use `?min=2`.
2. `season` is only filled when the client sends it — the replay tool defaults to empty.
3. No TLS: the phone talks plain HTTP because there is no domain and no 备案 yet. Pass codes and
   device tokens therefore travel in the clear, and the APK is unsigned (debug) for the same reason.
4. Backup retention and the off-site pull are shell + PowerShell, not a scheduled Windows task yet:
   `tools\pull_backup.ps1` has to be run by hand (or added to Task Scheduler).
5. The rate limiter is per process and in memory, which matches the current single-process
   deployment; running several workers would multiply the limits.

