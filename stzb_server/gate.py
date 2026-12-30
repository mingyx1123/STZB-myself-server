"""Invitation gate, reworked as season passes.

Model agreed with the owner:
* a pass = one code + one season + a capacity (default 30); several passes can run side by side, and a
  season may have several passes when one fills up;
* a device gets its own token at first activation and may later add passes (more seasons) with the same
  token — "two seasons on one device" is a first-class case;
* nothing is frozen: an old season simply stops producing data and its membership keeps read access;
* every device records which accounts it used, so a human can tell who a device belongs to before
  revoking it.

Only SHA-256 hashes of codes and tokens are stored; plaintext is returned exactly once.
"""

import hashlib
import hmac
import secrets
import time

from flask import request

SCHEMA = """
CREATE TABLE IF NOT EXISTS gate_devices (
    device_id    TEXT PRIMARY KEY,
    token_hash   TEXT NOT NULL UNIQUE,
    label        TEXT,
    default_label TEXT DEFAULT '',
    role         TEXT DEFAULT 'user',
    created_at   INTEGER NOT NULL,
    last_seen_at INTEGER DEFAULT 0,
    revoked      INTEGER DEFAULT 0,
    season       TEXT
);
CREATE TABLE IF NOT EXISTS gate_passes (
    pass_id    TEXT PRIMARY KEY,
    code_hash  TEXT NOT NULL UNIQUE,
    code       TEXT,
    season     TEXT,
    label      TEXT,
    union_name TEXT DEFAULT '',
    capacity   INTEGER DEFAULT 30,
    used       INTEGER DEFAULT 0,
    created_at INTEGER NOT NULL,
    revoked    INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS gate_device_seasons (
    device_id  TEXT NOT NULL,
    season     TEXT NOT NULL,
    pass_id    TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (device_id, season)
);
CREATE TABLE IF NOT EXISTS gate_device_accounts (
    device_id    TEXT NOT NULL,
    account_name TEXT NOT NULL,
    uid          INTEGER DEFAULT 0,
    day          TEXT NOT NULL,
    sightings    INTEGER DEFAULT 0,
    first_seen   INTEGER,
    last_seen    INTEGER,
    PRIMARY KEY (device_id, account_name, day)
);
CREATE TABLE IF NOT EXISTS gate_config (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

ACCOUNT_RETENTION_DAYS = 30
TOP_ACCOUNT_DAYS = 7
TOP_ACCOUNT_LIMIT = 3


def _hash(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _day(epoch=None):
    return time.strftime("%Y-%m-%d", time.localtime(epoch or time.time()))


def ensure_tables(conn):
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(gate_devices)")}
    if "season" not in columns:
        conn.execute("ALTER TABLE gate_devices ADD COLUMN season TEXT")
    if "role" not in columns:
        conn.execute("ALTER TABLE gate_devices ADD COLUMN role TEXT DEFAULT 'user'")
    if "default_label" not in columns:
        conn.execute("ALTER TABLE gate_devices ADD COLUMN default_label TEXT DEFAULT ''")
        # Existing rows only have the enrolment label; it is the best default we can recover. A phone
        # that reports its model on the next /v1/session overwrites it with the real one.
        conn.execute("UPDATE gate_devices SET default_label=COALESCE(label,'') "
                     "WHERE COALESCE(default_label,'')=''")
    pass_columns = {row[1] for row in conn.execute("PRAGMA table_info(gate_passes)")}
    if pass_columns and "code" not in pass_columns:
        conn.execute("ALTER TABLE gate_passes ADD COLUMN code TEXT")
    if pass_columns and "union_name" not in pass_columns:
        conn.execute("ALTER TABLE gate_passes ADD COLUMN union_name TEXT DEFAULT ''")
    account_columns = {row[1] for row in conn.execute("PRAGMA table_info(gate_device_accounts)")}
    if account_columns and "uid" not in account_columns:
        conn.execute("ALTER TABLE gate_device_accounts ADD COLUMN uid INTEGER DEFAULT 0")
    conn.commit()


def get_config(conn, key, default=None):
    row = conn.execute("SELECT value FROM gate_config WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_config(conn, key, value):
    conn.execute("INSERT INTO gate_config(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    conn.commit()


def bootstrap(conn, invite_code=None, admin_key=None, season=None):
    """Seed the admin key and convert the old single invite code into a pass on first run."""
    # The deploy environment is the source of truth: a redeploy with a new key must take effect instead
    # of silently keeping whichever key happened to be stored first.
    if admin_key:
        current = get_config(conn, "admin_key_hash")
        if not current or not hmac.compare_digest(current, _hash(admin_key)):
            set_config(conn, "admin_key_hash", _hash(admin_key))
    if invite_code and get_config(conn, "legacy_invite_migrated") is None:
        existing = conn.execute("SELECT COUNT(*) FROM gate_passes").fetchone()[0]
        if existing == 0:
            conn.execute(
                "INSERT INTO gate_passes(pass_id, code_hash, code, season, label, capacity, used, "
                "created_at) VALUES(?,?,?,?,?,?,?,?)",
                (secrets.token_hex(8), _hash(invite_code), invite_code,
                 season or get_config(conn, "invite_code_season", "") or "",
                 "旧邀请码迁移", 30, 0, int(time.time())),
            )
            conn.commit()
        set_config(conn, "legacy_invite_migrated", "1")
    # Idempotent backfill: any pass created before the code column existed can recover its plaintext
    # when the environment still carries the same code.
    if invite_code:
        for candidate in (invite_code, normalize_code(invite_code)):
            row = conn.execute(
                "SELECT pass_id FROM gate_passes WHERE code_hash=? AND (code IS NULL OR code='')",
                (_hash(candidate),),
            ).fetchone()
            if row is not None:
                conn.execute("UPDATE gate_passes SET code=? WHERE pass_id=?",
                             (normalize_code(candidate), row[0]))
                conn.commit()
                break
    _migrate_device_seasons(conn)


def _migrate_device_seasons(conn):
    """Devices carrying a single legacy season column get a membership row."""
    now = int(time.time())
    for row in conn.execute(
        "SELECT device_id, season FROM gate_devices WHERE season IS NOT NULL AND season <> ''"
    ).fetchall():
        conn.execute(
            "INSERT OR IGNORE INTO gate_device_seasons(device_id, season, pass_id, created_at) "
            "VALUES(?,?,?,?)",
            (row["device_id"], row["season"], None, now),
        )
        # Historical battles are labelled "unlabelled"; keep legacy devices able to read them so the
        # lineup panel does not go blank the moment season membership is enforced.
        conn.execute(
            "INSERT OR IGNORE INTO gate_device_seasons(device_id, season, pass_id, created_at) "
            "VALUES(?,?,?,?)",
            (row["device_id"], "unlabelled", None, now),
        )
    conn.commit()


def check_admin_key(conn, key):
    expected = get_config(conn, "admin_key_hash")
    return bool(expected) and hmac.compare_digest(expected, _hash(key))


PASS_PREFIX = "STZB-"
# 12 hex digits = 48 bits. The code is typed on a phone, so grouping goes in the display only; an
# 8-digit code was short enough that a script could grind through a useful fraction of the space.
PASS_CODE_HEX = 12


def normalize_code(code):
    """What a human types, turned into what we store: no spaces, upper case, one prefix dash."""
    text = "".join(str(code or "").split()).upper().replace("－", "-")
    if text.startswith("STZB") and not text.startswith(PASS_PREFIX):
        text = PASS_PREFIX + text[len("STZB"):]
    return text


def looks_like_pass_code(code):
    text = normalize_code(code)
    body = text[len(PASS_PREFIX):] if text.startswith(PASS_PREFIX) else text
    return body.isalnum() and 4 <= len(body) <= 32


# ---------------------------------------------------------------- passes
def create_pass(conn, admin_key, season, label="", capacity=30, union_name=""):
    if not check_admin_key(conn, admin_key) or not season:
        return None
    code = PASS_PREFIX + secrets.token_hex(PASS_CODE_HEX // 2).upper()
    pass_id = secrets.token_hex(8)
    conn.execute(
        "INSERT INTO gate_passes(pass_id, code_hash, code, season, label, union_name, capacity, used, "
        "created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (pass_id, _hash(code), code, season, (label or "")[:64], clean_union(union_name),
         max(1, int(capacity)), 0, int(time.time())),
    )
    conn.commit()
    return {"passId": pass_id, "code": code, "season": season, "capacity": capacity,
            "unionName": clean_union(union_name)}


# The game's alliance names contain a full-width vertical bar ("炸天丨满江红"), which is easy to get
# wrong by hand. Normalising here keeps one alliance from ending up as two near-identical strings.
UNION_MAX = 32


def clean_union(name):
    return "".join(str(name or "").split())[:UNION_MAX]


def set_pass_union(conn, admin_key, pass_id, union_name):
    """Attach the alliance this pass belongs to (人 can be a main ally or a branch/二盟)."""
    if not check_admin_key(conn, admin_key) or not pass_id:
        return False
    result = conn.execute(
        "UPDATE gate_passes SET union_name=? WHERE pass_id=?",
        (clean_union(union_name), pass_id))
    conn.commit()
    return result.rowcount > 0


def union_by_season(conn, device_id):
    """{season: 本同盟} for one device.

    A device may hold two seasons (two passes), each of which can point at a different alliance —
    a main alliance account and a branch (分盟/二盟) account are the normal case, not an edge case.
    """
    found = {}
    for row in conn.execute(
        "SELECT s.season, p.union_name FROM gate_device_seasons s "
        "JOIN gate_passes p ON p.pass_id = s.pass_id WHERE s.device_id=?",
        (device_id,),
    ):
        name = clean_union(row[1])
        if name and row[0] not in found:
            found[row[0]] = name
    # Memberships migrated before passes existed carry pass_id NULL: fall back to the pass that
    # was created for that season, newest first.
    for season in seasons_of(conn, device_id):
        if season in found:
            continue
        row = conn.execute(
            "SELECT union_name FROM gate_passes WHERE season=? AND COALESCE(union_name,'')<>'' "
            "ORDER BY created_at DESC LIMIT 1", (season,)).fetchone()
        if row and clean_union(row[0]):
            found[season] = clean_union(row[0])
    return found


def restore_pass(conn, admin_key, pass_id):
    """Allow new activations again (devices kicked earlier stay kicked)."""
    if not check_admin_key(conn, admin_key):
        return False
    conn.execute("UPDATE gate_passes SET revoked=0 WHERE pass_id=?", (pass_id,))
    conn.commit()
    return True


def pass_usage(conn, pass_id, season=""):
    """Distinct devices that hold a membership granted by this pass.

    Legacy memberships migrated before passes existed carry pass_id NULL, so rows for the same season are
    attributed to the pass as well; otherwise a migrated pass would always read 0.
    """
    row = conn.execute(
        "SELECT COUNT(DISTINCT s.device_id) FROM gate_device_seasons s "
        "JOIN gate_devices d ON d.device_id = s.device_id "
        "WHERE (s.pass_id=? OR (s.pass_id IS NULL AND s.season=? AND ? <> '')) "
        "AND COALESCE(d.revoked, 0) = 0",
        (pass_id, season, season),
    ).fetchone()
    return int(row[0] or 0)


def list_passes(conn):
    return [
        {
            "passId": row["pass_id"],
            # The admin page lists the code so it does not have to be copied at creation time.
            "code": (row["code"] or "") if "code" in row.keys() else "",
            "season": row["season"] or "",
            "label": row["label"] or "",
            "unionName": (row["union_name"] or "") if "union_name" in row.keys() else "",
            "capacity": row["capacity"],
            # Derived from memberships: the stored counter drifted whenever a pass was added to an
            # already-activated device.
            "used": pass_usage(conn, row["pass_id"], row["season"] or ""),
            "createdAt": row["created_at"],
            "revoked": bool(row["revoked"]),
        }
        for row in conn.execute("SELECT * FROM gate_passes ORDER BY created_at DESC")
    ]


def revoke_pass(conn, admin_key, pass_id, kick=False):
    """Stop new activations; kick=True also removes every device that came through this pass."""
    if not check_admin_key(conn, admin_key):
        return False
    conn.execute("UPDATE gate_passes SET revoked=1 WHERE pass_id=?", (pass_id,))
    if kick:
        device_ids = [row[0] for row in conn.execute(
            "SELECT DISTINCT device_id FROM gate_device_seasons WHERE pass_id=?", (pass_id,))]
        conn.execute("DELETE FROM gate_device_seasons WHERE pass_id=?", (pass_id,))
        for device_id in device_ids:
            remaining = conn.execute(
                "SELECT COUNT(*) FROM gate_device_seasons WHERE device_id=?", (device_id,)
            ).fetchone()[0]
            if remaining == 0:
                conn.execute("UPDATE gate_devices SET revoked=1 WHERE device_id=?", (device_id,))
    conn.commit()
    return True


# ---------------------------------------------------------------- enrolment / identity
def seasons_of(conn, device_id):
    return [row[0] for row in conn.execute(
        "SELECT season FROM gate_device_seasons WHERE device_id=? ORDER BY created_at DESC",
        (device_id,),
    )]


def device_season(conn, device_id):
    """The season this device currently reads, or '' when it holds none."""
    seasons = seasons_of(conn, device_id)
    return seasons[0] if seasons else ""


def _next_season_stamp(conn, device_id):
    """A created_at that is strictly newer than any membership the device already holds.

    Season order decides which season a device reads, and two activations in the same second would
    otherwise tie - the device would show whichever row sqlite happened to return first.
    """
    row = conn.execute("SELECT MAX(created_at) FROM gate_device_seasons WHERE device_id=?",
                       (device_id,)).fetchone()
    return max(int(time.time()), int(row[0] or 0) + 1)


def set_season(conn, device_id, season, force=False):
    """Bind a device to a season; `force` replaces the memberships it already holds.

    Added because `/v1/session/season` called both this and `device_season()` from the start and
    neither existed - every season pin answered HTTP 500. The rules the route wants are: a device
    with a season is already bound and needs `force` to move, and an unbound one may pin itself once.
    """
    season = str(season or "").strip()[:32]
    if not device_id or not season:
        return False
    # An empty season is the legacy "no season" marker, not a binding: a device holding only that
    # is still unbound and may pin (found by the first test that tried it).
    existing = [value for value in seasons_of(conn, device_id) if value]
    if existing and not force:
        return False
    if force:
        conn.execute("DELETE FROM gate_device_seasons WHERE device_id=? AND season<>?",
                     (device_id, season))
    else:
        conn.execute("DELETE FROM gate_device_seasons WHERE device_id=? AND season=''",
                     (device_id,))
    stamp = _next_season_stamp(conn, device_id)
    conn.execute(
        "INSERT INTO gate_device_seasons(device_id, season, pass_id, created_at) VALUES(?,?,?,?) "
        "ON CONFLICT(device_id, season) DO UPDATE SET created_at=excluded.created_at",
        (device_id, season, None, stamp))
    conn.commit()
    return True


def set_device_model(conn, device_id, model):
    """Record what the phone calls itself (Build.MODEL).

    Kept apart from `label` so renaming a device does not destroy the one string that says which box it
    is; the admin page shows this as the input's placeholder. Refreshed on every /v1/session because a
    row migrated from an older build only carries its enrolment label here.
    """
    model = "".join(str(model or "").split())[:64]
    if not device_id or not model:
        return False
    result = conn.execute(
        "UPDATE gate_devices SET default_label=? WHERE device_id=? AND COALESCE(default_label,'')<>?",
        (model, device_id, model))
    conn.commit()
    return result.rowcount > 0


def verify(conn, token, touch=True):
    if not token:
        return None
    row = conn.execute(
        "SELECT device_id, label, default_label, role, revoked FROM gate_devices WHERE token_hash=?",
        (_hash(token),),
    ).fetchone()
    if row is None or row["revoked"]:
        return None
    if touch:
        conn.execute("UPDATE gate_devices SET last_seen_at=? WHERE device_id=?",
                     (int(time.time()), row["device_id"]))
        conn.commit()
    return {
        "deviceId": row["device_id"],
        # What a human should see: the nickname if one was typed, otherwise what the phone calls itself.
        "label": (row["label"] or row["default_label"] or ""),
        "nickname": row["label"] or "",
        "defaultLabel": row["default_label"] or "",
        "role": row["role"] or "user",
        "seasons": seasons_of(conn, row["device_id"]),
    }


def enroll(conn, code, device_name, token=None, device_id=None):
    """First activation (no token) or adding another pass to an existing device (token given).

    `device_id` is an optional stable fingerprint. When it matches an existing live device the token is
    simply rotated (reinstall case) instead of creating a second record; when it matches a revoked
    device the request is refused, so reinstalling cannot undo a revocation.
    """
    # Look the code up as typed first (codes issued before normalization existed), then normalized.
    row = conn.execute(
        "SELECT pass_id, season, capacity, used, revoked FROM gate_passes WHERE code_hash=?",
        (_hash(code),),
    ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT pass_id, season, capacity, used, revoked FROM gate_passes WHERE code_hash=?",
            (_hash(normalize_code(code)),),
        ).fetchone()
    if row is None or row["revoked"]:
        return None
    pass_id, season = row["pass_id"], row["season"] or ""

    if token:
        existing = verify(conn, token, touch=False)
        if existing is None:
            return None
        device_id = existing["deviceId"]
    else:
        existing_device = None
        if device_id:
            existing_device = conn.execute(
                "SELECT device_id, revoked FROM gate_devices WHERE device_id=?", (device_id,)
            ).fetchone()
        if existing_device is not None and existing_device["revoked"]:
            return {"error": "revoked"}
        token = "stg_" + secrets.token_hex(24)
        if existing_device is not None:
            # Reinstall of a known device: rotate the token, keep history and the capacity slot. The
            # model is refreshed but a nickname the administrator typed is left alone.
            device_id = existing_device["device_id"]
            conn.execute(
                "UPDATE gate_devices SET token_hash=?, default_label=?, revoked=0 WHERE device_id=?",
                (_hash(token), (device_name or "")[:64], device_id),
            )
        else:
            if pass_usage(conn, pass_id, season) >= row["capacity"]:
                return None
            device_id = (device_id or secrets.token_hex(8))
            conn.execute(
                "INSERT INTO gate_devices(device_id, token_hash, label, default_label, role, "
                "created_at, last_seen_at) VALUES(?,?,?,?,?,?,?)",
                (device_id, _hash(token), "", (device_name or "")[:64], "user",
                 int(time.time()), 0),
            )
            # usage is derived in pass_usage(); the legacy column is left untouched

    # A new pass activation must become the season the device reads, so its stamp has to be newer
    # than the memberships it already holds - otherwise re-activating in the same second as an
    # earlier one leaves the device on the old season.
    conn.execute(
        "INSERT INTO gate_device_seasons(device_id, season, pass_id, created_at) VALUES(?,?,?,?) "
        "ON CONFLICT(device_id, season) DO UPDATE SET pass_id=excluded.pass_id, "
        "created_at=excluded.created_at",
        (device_id, season, pass_id, _next_season_stamp(conn, device_id)),
    )
    conn.commit()
    return {
        "deviceId": device_id,
        "token": token,
        "season": season,
        "seasons": seasons_of(conn, device_id),
    }


def set_device_label(conn, admin_key, device_id, label):
    """Rename a device. The label is otherwise whatever model string the phone sent at enrolment
    ("V2338A"), which stops being useful once a human has recognised whose phone it is."""
    if not check_admin_key(conn, admin_key) or not device_id:
        return False
    result = conn.execute(
        "UPDATE gate_devices SET label=? WHERE device_id=?",
        ("".join(str(label or "").split())[:64], device_id))
    conn.commit()
    return result.rowcount > 0


def set_role(conn, admin_key, device_id, role):
    if not check_admin_key(conn, admin_key) or role not in ("admin", "user"):
        return False
    conn.execute("UPDATE gate_devices SET role=? WHERE device_id=?", (role, device_id))
    conn.commit()
    return True


def revoke_device(conn, admin_key, device_id):
    if not check_admin_key(conn, admin_key):
        return False
    conn.execute("UPDATE gate_devices SET revoked=1 WHERE device_id=?", (device_id,))
    conn.commit()
    return True


def restore_device(conn, admin_key, device_id):
    """Undo a revoke; the device keeps its token and seasons."""
    if not check_admin_key(conn, admin_key):
        return False
    conn.execute("UPDATE gate_devices SET revoked=0 WHERE device_id=?", (device_id,))
    conn.commit()
    return True


# Labels the drills and verification tools give their throwaway devices. A bulk purge may only ever
# touch these; anything else has to be named by id, one at a time.
TEST_DEVICE_LABELS = ("verify-gate", "restore-check", "abuse-ok", "abuse-probe")


def purge_devices(conn, admin_key, device_ids=None, labels=None, test_only=False, dry_run=True):
    """Delete revoked test devices, plus their memberships and account sightings.

    Deleting a row is not cosmetic: a revoked device row is also the thing that refuses a reinstall
    of that fingerprint ("该设备已被停用，重新安装无法恢复"). So the rules stay deliberately narrow:

    * only revoked devices — a live one has to be revoked first, so the two steps stay visible;
    * never an admin device, whatever its label says;
    * a label outside TEST_DEVICE_LABELS is only touched when its device id is named explicitly.

    Returns None when the admin key is wrong, else
    {"deleted": [...], "skipped": [...], "dryRun": bool}. `skipped` says why, so a caller that
    asked for the wrong thing finds out instead of seeing an empty result.
    """
    if not check_admin_key(conn, admin_key):
        return None

    named = {str(value).strip() for value in (device_ids or []) if str(value).strip()}
    wanted_labels = {str(value).strip() for value in (labels or []) if str(value).strip()}

    deleted, skipped = [], []
    for row in conn.execute(
            "SELECT device_id, label, default_label, role, revoked FROM gate_devices").fetchall():
        device_id = row["device_id"]
        # The test tools pass their name as the enrolment label, which now lands in default_label.
        label = row["label"] or row["default_label"] or ""
        selected = (device_id in named) or (label and label in wanted_labels) or \
                   (test_only and label in TEST_DEVICE_LABELS)
        if not selected:
            continue
        reason = ""
        if not row["revoked"]:
            reason = "still active, revoke it first"
        elif (row["role"] or "user") == "admin":
            reason = "admin device, demote it first"
        if reason:
            skipped.append({"deviceId": device_id, "label": label, "reason": reason})
            continue
        seasons = conn.execute("SELECT COUNT(*) FROM gate_device_seasons WHERE device_id=?",
                               (device_id,)).fetchone()[0]
        accounts = conn.execute("SELECT COUNT(*) FROM gate_device_accounts WHERE device_id=?",
                                (device_id,)).fetchone()[0]
        deleted.append({"deviceId": device_id, "label": label, "seasons": seasons,
                        "accounts": accounts})
        if dry_run:
            continue
        conn.execute("DELETE FROM gate_device_seasons WHERE device_id=?", (device_id,))
        conn.execute("DELETE FROM gate_device_accounts WHERE device_id=?", (device_id,))
        conn.execute("DELETE FROM gate_devices WHERE device_id=?", (device_id,))
    if not dry_run:
        conn.commit()
    return {"deleted": deleted, "skipped": skipped, "dryRun": bool(dry_run),
            "testOnly": bool(test_only), "testLabels": list(TEST_DEVICE_LABELS)}


# ---------------------------------------------------------------- device accounts
def record_accounts(conn, device_id, entries):
    """entries: [{"name": str, "count": int, "uid": int?}]; the phone reports, the server aggregates.

    A name is the *owning player* of a clicked cell, never the cell/fort landmark: reporting the
    landmark made the admin list read "广平要塞 / 东武要塞4" instead of an account.
    """
    now = int(time.time())
    day = _day(now)
    written = 0
    for entry in entries or []:
        name = str(entry.get("name") or "").strip()[:32]
        if not name:
            continue
        count = max(1, min(1000, int(entry.get("count") or 1)))
        try:
            uid = max(0, int(entry.get("uid") or 0))
        except (TypeError, ValueError):
            uid = 0
        conn.execute(
            "INSERT INTO gate_device_accounts(device_id, account_name, uid, day, sightings, first_seen, "
            "last_seen) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(device_id, account_name, day) DO UPDATE SET "
            "sightings=sightings+excluded.sightings, last_seen=excluded.last_seen, "
            # An id learned later replaces a zero, but a known id is never wiped by a later report
            # that could not resolve it.
            "uid=CASE WHEN excluded.uid > 0 THEN excluded.uid ELSE uid END",
            (device_id, name, uid, day, count, now, now),
        )
        written += 1
    # Retention: a month is plenty to recognise a device.
    conn.execute("DELETE FROM gate_device_accounts WHERE day < ?",
                 (_day(now - ACCOUNT_RETENTION_DAYS * 86400),))
    conn.commit()
    return written


def top_accounts(conn, device_id, days=TOP_ACCOUNT_DAYS, limit=TOP_ACCOUNT_LIMIT):
    since = _day(int(time.time()) - days * 86400)
    return [
        {"name": row[0], "sightings": row[1], "lastSeen": row[2], "uid": row[3] or 0}
        for row in conn.execute(
            "SELECT account_name, SUM(sightings) AS total, MAX(last_seen) AS last, MAX(uid) AS uid "
            "FROM gate_device_accounts WHERE device_id=? AND day >= ? "
            "GROUP BY account_name ORDER BY total DESC, last DESC LIMIT ?",
            (device_id, since, limit),
        )
    ]


def devices(conn):
    listing = []
    for row in conn.execute("SELECT * FROM gate_devices ORDER BY created_at DESC"):
        nickname = row["label"] or ""
        default_label = (row["default_label"] or "") if "default_label" in row.keys() else ""
        listing.append({
            "deviceId": row["device_id"],
            # Display value: nickname if the administrator typed one, else the phone's own model name.
            "label": nickname or default_label,
            "nickname": nickname,
            "defaultLabel": default_label,
            "role": row["role"] or "user",
            "createdAt": row["created_at"],
            "lastSeenAt": row["last_seen_at"],
            "revoked": bool(row["revoked"]),
            "seasons": seasons_of(conn, row["device_id"]),
            "accounts": top_accounts(conn, row["device_id"]),
        })
    return listing


# ---------------------------------------------------------------- public routes
def register_routes(app, connect, json_response):
    def body():
        return request.get_json(silent=True) or {}

    @app.post("/v1/gate/enroll")
    def _enroll():
        payload = body()
        conn = connect()
        try:
            result = enroll(
                conn,
                str(payload.get("code") or ""),
                str(payload.get("deviceName") or ""),
                token=(payload.get("token") or None),
                device_id=(str(payload.get("deviceId") or "")[:32] or None),
            )
        finally:
            conn.close()
        if result is None:
            return json_response({"ok": False, "error": {
                "code": "PASS_INVALID", "message": "通行证无效、已撤销或已满"}}, 403)
        if result.get("error") == "revoked":
            return json_response({"ok": False, "error": {
                "code": "DEVICE_REVOKED",
                "message": "该设备已被停用，重新安装无法恢复，请联系管理员"}}, 403)
        return json_response({"ok": True, **result})
