"""Paths and tunables. Everything is overridable by environment variable."""

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT_DIR = PACKAGE_DIR.parent

# Server state
DATA_DIR = Path(os.environ.get("STZB_SERVER_DATA") or (ROOT_DIR / "data"))
DB_PATH = Path(os.environ.get("STZB_SERVER_DB") or (DATA_DIR / "stzb_server.db"))
SCHEMA_PATH = PACKAGE_DIR / "schema.sql"

# The battle parser and its name tables are vendored inside this package (stzb_server/parser), so a
# deploy no longer reads the stzb_watcher checkout. `tools/build_parser_data.py` regenerates the
# tables from a checkout when the game adds heroes or skills.
PARSER_DATA_DIR = PACKAGE_DIR / "parser" / "data"
HERO_NAMES_CSV = PARSER_DATA_DIR / "hero_names.csv"
SKILL_NAMES_CSV = PARSER_DATA_DIR / "skill_names.csv"

# Auth: a static bearer token for the PC uploader and local tooling, plus the invitation gate
# for phones. auth.authorize() is the only place that decides.
TOKEN = os.environ.get("STZB_SERVER_TOKEN") or "dev-token"
INVITE_CODE = os.environ.get("STZB_INVITE_CODE") or ""
# The season the current invite code grants. One code = one season.
INVITE_SEASON = os.environ.get("STZB_INVITE_SEASON") or ""
ADMIN_KEY = os.environ.get("STZB_ADMIN_KEY") or ""

# APK distribution for phones that are not on the developer's LAN. The URL carries a random key so
# the directory is not enumerable; an empty key disables the route entirely.
DOWNLOAD_KEY = os.environ.get("STZB_DOWNLOAD_KEY") or ""
APK_DIR = Path(os.environ.get("STZB_APK_DIR") or (DATA_DIR / "apk"))

HOST = os.environ.get("STZB_SERVER_HOST") or "127.0.0.1"
PORT = int(os.environ.get("STZB_SERVER_PORT") or 8790)

# The service is currently reached directly (no reverse proxy), so X-Forwarded-For is a header a
# client chooses and must not be trusted: honouring it would let an attacker pick its own rate-limit
# bucket. Turn this on only when the service really sits behind a proxy.
TRUST_FORWARDED = (os.environ.get("STZB_TRUST_FORWARDED") or "").strip() in ("1", "true", "yes")

# Abuse limits (see ratelimit.py). Pass codes and the admin key are the only secrets in the system,
# so guessing them has to cost time. A mobile carrier puts many users behind one address, which is
# why the enrolment limit is generous and keyed by device fingerprint as well.
ENROLL_FAIL_LIMIT = int(os.environ.get("STZB_ENROLL_FAIL_LIMIT") or 5)
ENROLL_FAIL_WINDOW = int(os.environ.get("STZB_ENROLL_FAIL_WINDOW") or 600)
ENROLL_BACKOFF_BASE = int(os.environ.get("STZB_ENROLL_BACKOFF_BASE") or 60)
ENROLL_BACKOFF_MAX = int(os.environ.get("STZB_ENROLL_BACKOFF_MAX") or 1800)
ADMIN_FAIL_LIMIT = int(os.environ.get("STZB_ADMIN_FAIL_LIMIT") or 5)
ADMIN_FAIL_WINDOW = int(os.environ.get("STZB_ADMIN_FAIL_WINDOW") or 900)
ADMIN_BACKOFF_BASE = int(os.environ.get("STZB_ADMIN_BACKOFF_BASE") or 300)
ADMIN_BACKOFF_MAX = int(os.environ.get("STZB_ADMIN_BACKOFF_MAX") or 3600)

# Aggregation knobs
# How many of a player's lineups the snapshot keeps. Raised from 3 to 10 on 2026-12-11: the
# owner wants the ten most recent lineups per player, and the document is small (617 teams for
# 482 players was 270 KB, so ten each stays in the hundreds of KB).
MOBILE_TEAMS_PER_PLAYER = 10
COUNTER_MIN_GAMES = 5            # a counter pair needs this many games to be reported
