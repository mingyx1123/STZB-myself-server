"""HTTP surface.

    GET  /v1/health                  no auth
    POST /v1/ingest                  auth — decoded game bodies in, battle rows out
    GET  /v1/mobile/snapshot         auth — the whole phone document, ETag aware
    GET  /v1/web/counters            auth — lineup vs lineup win rates
    POST /v1/admin/rebuild           auth — rebuild the cached snapshot now
    GET  /v1/admin/requests          admin key — recent request log (diagnostics)
    POST /v1/client/log              auth — phone diagnostics upload (crash traces)
    GET  /v1/admin/client-logs       admin key — newest diagnostics uploads
    GET  /dl/<key>/<file>            public with a random key — APK download off the LAN
    GET  /v1/session                 auth — who am I, and which season am I pinned to
    *    /v1/gate/*                  self-authenticating invitation endpoints (see gate.py)

The phone document is computed on demand and returned with an ETag, so a client that already
has it gets a 304. `/v1/admin/requests` exists so "did my phone actually reach the server?" can
be answered without adb or a terminal on the phone.
"""

import hashlib
import json
import sys
import time
from collections import deque
from pathlib import Path

from flask import Flask, Response, g, request, send_from_directory

from . import (adminapi, auth, clientlog, config, gate, ingest, ratelimit, snapshot, store,
               webapi)

_snapshot_cache = {}

# Recent request ring buffer. Paths only (no query string) so nothing sensitive is retained.
_requests = deque(maxlen=400)

PUBLIC_PATHS = (
    "/v1/health",
    "/v1/admin/requests",
    "/v1/admin/client-logs",
    "/v1/admin/device-role",
    "/v1/admin/device-season",
    "/v1/admin/passes",
    "/v1/admin/passes/revoke",
    "/v1/admin/passes/restore",
    "/v1/admin/devices",
    "/v1/admin/devices/revoke",
    "/v1/admin/devices/restore",
    "/v1/admin/devices/role",
    "/v1/admin/devices/purge",
    "/v1/admin/diagnostics",
    "/admin",
    "/web",
)
PUBLIC_PREFIXES = ("/v1/gate/", "/dl/")

# Doors that answer to a secret someone could try to guess. Each failed attempt costs the caller a
# longer wait (see ratelimit.py); the admin surface is one key, so it is limited per client address.
ADMIN_PREFIXES = ("/v1/admin/",)
ADMIN_PAGE = "/admin"
ENROLL_PATH = "/v1/gate/enroll"


def _json(payload, status=200, headers=None):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    response = Response(body, status=status, mimetype="application/json")
    response.headers["Cache-Control"] = "no-store"
    for key, value in (headers or {}).items():
        response.headers[key] = value
    return response


def create_app(db_path=None, limiter=None):
    store.open_database(db_path).close()  # create + verify schema once at startup
    bootstrap = store.connect(db_path)
    try:
        gate.ensure_tables(bootstrap)
        gate.bootstrap(bootstrap, config.INVITE_CODE, config.ADMIN_KEY, config.INVITE_SEASON)
    finally:
        bootstrap.close()

    limiter = limiter or ratelimit.from_config(config)

    app = Flask(__name__)
    gate.register_routes(app, lambda: store.connect(db_path), _json)
    adminapi.register_routes(app, lambda: store.connect(db_path), _json, gate, clientlog, config)
    webapi.register_routes(app, lambda: store.connect(db_path), _json, config)

    def _is_admin_door(path):
        return path == ADMIN_PAGE or path.startswith(ADMIN_PREFIXES)

    def _rate_key():
        """The limiter key for this request, or None when the door is not guarded."""
        if request.path == ENROLL_PATH:
            body = request.get_json(silent=True) or {}
            return ("enroll", limiter.enroll_key(request.headers, request.remote_addr,
                                                 str(body.get("deviceId") or "")))
        if _is_admin_door(request.path):
            return ("admin", limiter.admin_key(request.headers, request.remote_addr))
        return None

    def _too_many(seconds, allowed):
        """429 with Retry-After. `allowed` routes the caller to the right door in the message."""
        if allowed == "enroll":
            message = "通行证尝试过于频繁，请 %d 秒后再试" % seconds
        else:
            message = "管理密钥尝试过于频繁，请 %d 秒后再试" % seconds
        return _json({"ok": False,
                      "error": {"code": "RATE_LIMITED", "message": message,
                                "retryAfter": seconds}},
                     429, {"Retry-After": str(seconds)})

    @app.before_request
    def _guard():
        # Guessing costs time: ask the failure record before any secret is compared.
        rate = _rate_key()
        g.rate_key = rate
        if rate is not None:
            backoff = limiter.enroll if rate[0] == "enroll" else limiter.admin
            wait = backoff.retry_after(rate[1])
            if wait:
                return _too_many(wait, rate[0])

        if request.path in PUBLIC_PATHS or request.path.startswith(PUBLIC_PREFIXES):
            return None
        caller = auth.identity(request.headers)
        if caller is None:
            return _json({"ok": False, "error": {"code": "UNAUTHORIZED",
                                                 "message": "缺少或错误的访问令牌"}}, 401)
        # Handlers read g.caller to know whether they are a season-pinned device or tooling.
        g.caller = caller
        return None

    @app.after_request
    def _record(response):
        _requests.append({
            "t": int(time.time()),
            "ip": request.headers.get("X-Forwarded-For") or request.remote_addr or "",
            "method": request.method,
            "path": request.path,
            "status": response.status_code,
            "ua": (request.headers.get("User-Agent") or "")[:40],
        })
        # Wrong secret = one more strike; right secret = the record is cleared. The admin UI keeps
        # working while a script hammering the door is throttled, because it never fails.
        rate = getattr(g, "rate_key", None)
        if rate is not None:
            backoff = limiter.enroll if rate[0] == "enroll" else limiter.admin
            if response.status_code in (401, 403):
                backoff.failure(rate[1])
            elif response.status_code < 400:
                backoff.success(rate[1])
            limiter.sweep()
        return response

    @app.get("/v1/session")
    def session():
        caller = getattr(g, "caller", {"kind": "device", "deviceId": "", "label": "", "season": ""})
        device_id = caller.get("deviceId", "")
        season = caller.get("season", "")
        model = str(request.args.get("model") or "").strip()
        conn = store.connect(db_path)
        try:
            # The season a plain invite code lands in: the configured one, else the newest with data.
            # This called a gate.invite_season() that never existed, so every /v1/session 500'd.
            invite = config.INVITE_SEASON or store.latest_season(conn)
            # 本同盟 comes from the pass, per season: a main-alliance account and a branch (二盟)
            # account on the same phone must not share one answer.
            unions = gate.union_by_season(conn, device_id) if device_id else {}
            # What the phone calls itself, so renaming a device never destroys the one string that
            # says which box it is. Sent on every session: rows migrated from older builds only have
            # their enrolment label stored here.
            if device_id and model:
                gate.set_device_model(conn, device_id, model)
        finally:
            conn.close()
        return _json({
            "ok": True,
            # "kind" is how the caller authenticated; "role" is what it may do.
            "kind": caller.get("kind", ""),
            "role": caller.get("role", "user"),
            "deviceId": device_id,
            "label": caller.get("label", ""),
            # Empty season means "pinned to nothing": the newest battle wins, as before.
            "season": season,
            "seasons": caller.get("seasons", []),
            "inviteSeason": invite,
            # What the overlay's 全/友/敌 filter compares against, plus every season's answer so a
            # season switch does not need another round trip.
            "unionName": unions.get(season, ""),
            "unions": unions,
        })

    @app.get("/v1/army-lineups")
    def army_lineups():
        """Newest battle lineup per army id — the overlay's "who is this army" answer.

        The client sends the army ids it currently draws on the map (`ids=a,b,c`, at most 50) plus the
        season it is playing, and gets back `{armyId: {heroes, levels via heroes[].level, battleId, …}}`.
        A device token is forced to its own pinned season: an army id is only meaningful inside the
        season it was fought in, and letting a season query parameter override that would mix worlds.
        """
        caller = getattr(g, "caller", None) or {}
        season = str(request.args.get("season") or "").strip()[:32]
        if caller.get("kind") == "device" and caller.get("season"):
            season = caller["season"]
        raw_ids = str(request.args.get("ids") or "")
        ids = [part.strip() for part in raw_ids.split(",") if part.strip()]
        if len(ids) > store.MAX_LINEUP_IDS:
            return _json({"ok": False, "error": {
                "code": "INVALID_INPUT",
                "message": "一次最多查询 %d 个部队 ID" % store.MAX_LINEUP_IDS}}, 400)
        conn = store.connect(db_path)
        try:
            if not season:
                season = config.INVITE_SEASON or store.latest_season(conn)
            items = store.army_lineups(conn, season, ids)
        finally:
            conn.close()
        return _json({"ok": True, "season": season, "items": items})

    @app.post("/v1/session/season")
    def pin_season():
        """Let an unlabelled device pin its season once (the startup prompt calls this)."""
        caller = getattr(g, "caller", None) or {}
        body = request.get_json(silent=True) or {}
        season = str(body.get("season") or "").strip()[:32]
        if not season:
            return _json({"ok": False, "error": {"code": "INVALID_INPUT",
                                                 "message": "season 不能为空"}}, 400)
        if caller.get("kind") != "device" or not caller.get("deviceId"):
            return _json({"ok": False, "error": {"code": "FORBIDDEN",
                                                 "message": "只有设备令牌可以绑定自己的赛季"}}, 403)
        # Admin devices may set and change their own season; ordinary devices are bound by their
        # invite code and only get the one-time pin when the code carried no season.
        is_admin = caller.get("role") == "admin"
        conn = store.connect(db_path)
        try:
            current = gate.device_season(conn, caller["deviceId"])
            if current and not is_admin:
                return _json({"ok": False, "error": {
                    "code": "ALREADY_PINNED",
                    "message": "本赛季已绑定（%s），如需更改请联系管理员" % current}}, 403)
            gate.set_season(conn, caller["deviceId"], season, force=is_admin)
        finally:
            conn.close()
        return _json({"ok": True, "season": season, "changedFrom": current})

    @app.post("/v1/admin/device-role")
    def admin_device_role():
        """Promote/demote a device (admin key only)."""
        body = request.get_json(silent=True) or {}
        conn = store.connect(db_path)
        try:
            if not gate.check_admin_key(conn, str(body.get("adminKey") or "")):
                return _json({"ok": False, "error": {"code": "FORBIDDEN",
                                                     "message": "管理密钥无效"}}, 403)
            device_id = str(body.get("deviceId") or "")
            role = str(body.get("role") or "user")
            if role not in ("admin", "user"):
                return _json({"ok": False, "error": {"code": "INVALID_INPUT",
                                                     "message": "role 只能是 admin 或 user"}}, 400)
            if not device_id:
                return _json({"ok": False, "error": {"code": "INVALID_INPUT",
                                                     "message": "deviceId 不能为空"}}, 400)
            gate.set_role(conn, device_id, role)
        finally:
            conn.close()
        return _json({"ok": True, "deviceId": device_id, "role": role})

    @app.post("/v1/admin/device-season")
    def admin_device_season():
        """Bind any device to a season, including changing an existing one."""
        body = request.get_json(silent=True) or {}
        season = str(body.get("season") or "").strip()[:32]
        conn = store.connect(db_path)
        try:
            if not gate.check_admin_key(conn, str(body.get("adminKey") or "")):
                return _json({"ok": False, "error": {"code": "FORBIDDEN",
                                                     "message": "管理密钥无效"}}, 403)
            device_id = str(body.get("deviceId") or "")
            if not device_id or not season:
                return _json({"ok": False, "error": {"code": "INVALID_INPUT",
                                                     "message": "deviceId 与 season 都不能为空"}}, 400)
            previous = gate.device_season(conn, device_id)
            gate.set_season(conn, device_id, season, force=True)
        finally:
            conn.close()
        return _json({"ok": True, "deviceId": device_id, "season": season, "changedFrom": previous})

    @app.get("/v1/health")
    def health():
        conn = store.connect(db_path)
        try:
            battles = conn.execute("SELECT COUNT(*) FROM battles_v2").fetchone()[0]
            heroes = conn.execute("SELECT COUNT(*) FROM battle_heroes").fetchone()[0]
            players = conn.execute(
                "SELECT COUNT(DISTINCT name) FROM ("
                " SELECT atk_name name FROM battles_v2 UNION ALL SELECT def_name FROM battles_v2)"
                " WHERE name IS NOT NULL AND name <> ''").fetchone()[0]
            devices = conn.execute("SELECT COUNT(*) FROM gate_devices WHERE revoked=0").fetchone()[0]
        finally:
            conn.close()
        return _json({"ok": True, "battles": battles, "heroes": heroes,
                      "players": players, "devices": devices})

    @app.get("/v1/admin/requests")
    def admin_requests():
        conn = store.connect(db_path)
        try:
            allowed = gate.check_admin_key(conn, request.args.get("adminKey") or "")
        finally:
            conn.close()
        if not allowed:
            return _json({"ok": False, "error": {"code": "FORBIDDEN",
                                                 "message": "管理密钥无效"}}, 403)
        try:
            limit = min(200, max(1, int(request.args.get("limit") or 50)))
        except ValueError:
            limit = 50
        entries = list(_requests)[-limit:]
        return _json({"ok": True, "count": len(entries), "requests": entries})

    @app.get("/dl/<key>/<path:filename>")
    def download(key, filename):
        # The key is the whole authentication: the phone only needs a browser, and a 76 MB debug build
        # should not be world-readable. constant-time compare keeps the key out of timing analysis.
        expected = config.DOWNLOAD_KEY
        if not expected:
            return _json({"ok": False, "error": {"code": "DISABLED", "message": "下载未配置"}}, 404)
        import hmac

        if not hmac.compare_digest(key, expected):
            return _json({"ok": False, "error": {"code": "FORBIDDEN", "message": "下载密钥无效"}}, 403)
        directory = Path(config.APK_DIR)
        target = directory / filename
        if not target.is_file() or ".." in filename:
            names = sorted(p.name for p in directory.glob("*.apk")) if directory.is_dir() else []
            return _json({"ok": False, "error": {"code": "NOT_FOUND", "message": "文件不存在",
                                                 "available": names}}, 404)
        return send_from_directory(directory, filename, as_attachment=True, conditional=True)

    @app.post("/v1/device/accounts")
    def device_accounts():
        """The phone reports which character names it saw on this device (no local statistics)."""
        caller = getattr(g, "caller", None) or {}
        if caller.get("kind") != "device" or not caller.get("deviceId"):
            return _json({"ok": False, "error": {"code": "FORBIDDEN",
                                                 "message": "只有设备令牌可以上报账号"}}, 403)
        payload = request.get_json(silent=True) or {}
        entries = payload.get("items")
        if not isinstance(entries, list):
            return _json({"ok": False, "error": {"code": "INVALID_INPUT",
                                                 "message": "items 必须是数组"}}, 400)
        conn = store.connect(db_path)
        try:
            written = gate.record_accounts(conn, caller["deviceId"], entries)
        finally:
            conn.close()
        return _json({"ok": True, "recorded": written})

    @app.post("/v1/client/log")
    def client_log():
        body = request.get_json(silent=True) or {}
        text = body.get("body")
        if not isinstance(text, str) or not text.strip():
            return _json({"ok": False, "error": {"code": "INVALID_INPUT",
                                                 "message": "body 必须是非空字符串"}}, 400)
        name = clientlog.save(
            data_dir=config.DATA_DIR,
            device=request.headers.get("X-STZB-Device") or body.get("device") or "",
            kind=str(body.get("kind") or "log"),
            body=text,
            app_version=str(body.get("appVersion") or ""),
        )
        return _json({"ok": True, "stored": name})

    @app.get("/v1/admin/client-logs")
    def admin_client_logs():
        conn = store.connect(db_path)
        try:
            allowed = gate.check_admin_key(conn, request.args.get("adminKey") or "")
        finally:
            conn.close()
        if not allowed:
            return _json({"ok": False, "error": {"code": "FORBIDDEN",
                                                 "message": "管理密钥无效"}}, 403)
        try:
            limit = min(50, max(1, int(request.args.get("limit") or 10)))
        except ValueError:
            limit = 10
        entries = clientlog.list_recent(config.DATA_DIR, limit)
        return _json({"ok": True, "count": len(entries), "entries": entries})

    @app.post("/v1/ingest")
    def do_ingest():
        body = request.get_json(silent=True) or {}
        items = body.get("items")
        if not isinstance(items, list):
            return _json({"ok": False, "error": {"code": "INVALID_INPUT",
                                                 "message": "items 必须是数组"}}, 400)
        # A device contributes only to its own season; tooling may name one explicitly.
        season = auth.scope_season(getattr(g, "caller", None), str(body.get("season") or ""))
        profile_id = str(body.get("profileId") or "")
        conn = store.connect(db_path)
        try:
            stats = ingest.ingest_payloads(conn, items, season=season, profile_id=profile_id)
        finally:
            conn.close()
        if stats["inserted"] or stats["duplicate"]:
            _snapshot_cache.pop(season, None)
        stats["ok"] = True
        return _json(stats)

    @app.get("/v1/mobile/snapshot")
    def mobile_snapshot():
        season = auth.scope_season(getattr(g, "caller", None), request.args.get("season") or "")
        conn = store.connect(db_path)
        try:
            document = snapshot.mobile_snapshot(conn, season or None)
        finally:
            conn.close()
        body = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        etag = hashlib.sha256(body).hexdigest()[:32]
        if request.headers.get("If-None-Match") == etag:
            return Response(status=304, headers={"ETag": etag, "Cache-Control": "no-store"})
        return _json(document, headers={"ETag": etag})

    @app.get("/v1/web/counters")
    def counters():
        season = auth.scope_season(getattr(g, "caller", None), request.args.get("season") or "")
        try:
            minimum = int(request.args.get("min") or config.COUNTER_MIN_GAMES)
        except ValueError:
            minimum = config.COUNTER_MIN_GAMES
        conn = store.connect(db_path)
        try:
            document = snapshot.counter_matrix(conn, season or None, minimum)
        finally:
            conn.close()
        return _json(document)

    @app.post("/v1/admin/rebuild")
    def rebuild():
        body = request.get_json(silent=True) or {}
        season = auth.scope_season(getattr(g, "caller", None),
                                   str(body.get("season") or request.args.get("season") or ""))
        conn = store.connect(db_path)
        try:
            document = snapshot.mobile_snapshot(conn, season or None)
        finally:
            conn.close()
        _snapshot_cache.pop(season, None)
        return _json({"ok": True, "season": season, "playerCount": document["playerCount"],
                      "generatedAt": document["generatedAt"]})

    @app.get("/v1/lineups")
    def lineups():
        """Lineups imported from the purchased query service, grouped by player.

        Separate from `/v1/mobile/snapshot` on purpose: that document is built from our own battle
        reports and is what the overlay recognises armies with, while this one carries what the query
        service knows (hero country/troop, tactics, treasure, exchange ratio). Mixing the two would
        make "where did this lineup come from" unanswerable.

        Query: `season` (mapped to the vendor's server name, device tokens are forced to their own),
        `player` (substring), `limit` (teams, default all), `sort` (`exchange`|`battles`|`player`).
        """
        caller = getattr(g, "caller", None)
        season = auth.scope_season(caller, request.args.get("season") or "")
        player = (request.args.get("player") or "").strip()
        try:
            limit = min(5000, max(1, int(request.args.get("limit") or 5000)))
        except ValueError:
            limit = 5000
        sort = request.args.get("sort") or "exchange"

        conn = store.connect(db_path)
        try:
            table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='vendor_teams'"
            ).fetchone()
            if table is None:
                return _json({"ok": True, "server": season, "count": 0, "players": [],
                              "note": "no vendor lineups imported yet"})
            servers = [row[0] for row in conn.execute(
                "SELECT DISTINCT server FROM vendor_teams ORDER BY server DESC").fetchall()]
            server = season if season in servers else (servers[0] if servers else season)
            order = {"exchange": "exchange DESC", "battles": "battles DESC",
                     "player": "player ASC"}.get(sort, "exchange DESC")
            params = [server]
            where = "server=?"
            if player:
                where += " AND player LIKE ?"
                params.append("%" + player + "%")
            rows = conn.execute(
                "SELECT * FROM vendor_teams WHERE " + where + " ORDER BY " + order + " LIMIT ?",
                params + [limit]).fetchall()
            fetched_at = conn.execute(
                "SELECT MAX(fetched_at) FROM vendor_teams WHERE server=?", (server,)).fetchone()[0] or 0
        finally:
            conn.close()

        grouped = {}
        for row in rows:
            entry = grouped.setdefault(row["player"], {
                "name": row["player"], "alliance": row["alliance"] or "", "teams": [],
            })
            entry["teams"].append({
                "heroes": [
                    {"slot": slot, "id": row[slot + "_id"], "name": row[slot + "_name"],
                     "level": row[slot + "_level"], "red": row[slot + "_red"],
                     "troop": row[slot + "_troop"], "country": row[slot + "_country"],
                     "tactic": row[slot + "_tactic"], "treasure": row[slot + "_treasure"]}
                    for slot in ("main", "middle", "front")
                ],
                "red": row["team_red"], "completeness": row["completeness"],
                "tacticLevel": row["tactic_level"], "battles": row["battles"],
                "kills": row["kills"], "losses": row["losses"], "merit": row["merit"],
                "exchange": row["exchange"], "lastSeen": row["last_seen"],
            })
        players = sorted(grouped.values(), key=lambda item: (-len(item["teams"]), item["name"]))
        return _json({"ok": True, "server": server, "count": len(rows), "fetchedAt": fetched_at,
                      "playerCount": len(players), "players": players})

    return app


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    host = config.HOST
    port = config.PORT
    for index, flag in enumerate(argv):
        if flag == "--host" and index + 1 < len(argv):
            host = argv[index + 1]
        if flag == "--port" and index + 1 < len(argv):
            port = int(argv[index + 1])
    print("stzb_server -> http://%s:%d/ (db: %s)" % (host, port, config.DB_PATH), flush=True)
    create_app().run(host=host, port=port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
