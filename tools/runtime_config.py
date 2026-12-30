"""Shared runtime configuration for command-line tools.

Secrets are read only from the process environment. This module intentionally does not load
.env files or provide secret defaults.
"""

import os

DEFAULT_BASE_URL = "http://39.106.188.50:8790"
BASE_URL = (os.environ.get("STZB_BASE_URL") or "").strip().rstrip("/") or DEFAULT_BASE_URL


def require_env(name):
    """Return a non-empty environment variable or stop before any request is sent."""
    value = (os.environ.get(name) or "").strip()
    if not value:
        raise SystemExit(
            "Missing required environment variable %s; set it before running this tool." % name
        )
    return value


def require_admin_key():
    return require_env("STZB_ADMIN_KEY")


def require_server_token():
    return require_env("STZB_SERVER_TOKEN")


def require_device_token():
    return require_env("STZB_DEVICE_TOKEN")
