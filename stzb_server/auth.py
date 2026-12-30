"""Access control.

Two kinds of caller are accepted:

* the static bearer token (`STZB_SERVER_TOKEN`) — used by the PC uploader and by local tooling;
* a device token issued by the invitation gate (`stzb_server.gate`) — used by phones and by
  anyone you invited.

A device is pinned to one season at enrolment. `identity()` returns that season so the routes can
force it: a modified APK cannot read or pollute another season by sending a different value.
"""

import hmac

from . import config, gate, store


def _bearer(headers):
    given = headers.get("Authorization") or ""
    if given.lower().startswith("bearer "):
        return given[7:].strip()
    return (headers.get("X-STZB-Token") or "").strip()


def _admin_header(headers):
    """The admin page and the web UI authenticate with the admin key header, never a URL param."""
    given = headers.get("X-STZB-Admin") or ""
    if not given:
        return None
    conn = store.connect()
    try:
        if not gate.check_admin_key(conn, given.strip()):
            return None
    finally:
        conn.close()
    # Admin sees every season and may ask for any of them.
    return {"kind": "admin", "deviceId": "", "label": "admin", "season": "", "seasons": [],
            "role": "admin"}


def identity(headers):
    """{kind, deviceId, label, season} for a valid caller, else None."""
    admin = _admin_header(headers)
    if admin is not None:
        return admin
    token = _bearer(headers)
    if not token:
        return None
    expected = config.TOKEN or ""
    if expected and hmac.compare_digest(token, expected):
        # Static token = tooling/admin: no season restriction.
        return {"kind": "static", "deviceId": "", "label": "static", "season": "", "role": "admin"}
    if not token.startswith("stg_"):
        return None
    conn = store.connect()
    try:
        verified = gate.verify(conn, token)
    finally:
        conn.close()
    if verified is None:
        return None
    return {
        "kind": "device",
        "deviceId": verified["deviceId"],
        "label": verified["label"],
        # A device may belong to several seasons (several passes); the list is the authorisation set.
        "seasons": verified["seasons"],
        "season": (verified["seasons"][0] if verified["seasons"] else ""),
        "role": verified["role"],
    }


def authorize(headers):
    return identity(headers) is not None


def scope_season(caller, requested):
    """The season a caller is actually allowed to use.

    A device may hold several seasons (one per activated pass); it can ask for any of them and defaults
    to the most recently activated. Everyone else (static token, admin key) may ask for anything, and an
    empty request means "whatever the newest battle says".
    """
    if caller and caller.get("kind") == "device":
        seasons = caller.get("seasons") or []
        if not seasons:
            return ""
        if requested and requested in seasons:
            return requested
        return seasons[0]
    return requested or ""
