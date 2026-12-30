"""Client-side diagnostics from phones.

The phone is the only place a capture crash is visible: no adb, no logcat, no terminal. So the
app uploads whatever it managed to persist (an uncaught-exception trace, plus the step journal it
writes before each risky native call) and this module keeps the uploads on disk.

One file per upload under `<data dir>/client_logs/`, named by arrival time and device label so
`ls` alone tells you the story. Nothing here is parsed by the rest of the server.
"""

import re
import time
from pathlib import Path

MAX_BODY_BYTES = 64 * 1024
MAX_KEPT_FILES = 200
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def log_dir(data_dir):
    path = Path(data_dir) / "client_logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe(text, fallback):
    cleaned = _SAFE.sub("_", (text or "").strip())[:60]
    return cleaned or fallback


def save(data_dir, device, kind, body, app_version=""):
    """Persist one upload. Returns the file name that was written."""
    directory = log_dir(data_dir)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    name = "%s_%s_%s.txt" % (stamp, _safe(device, "unknown"), _safe(kind, "log"))
    payload = body.encode("utf-8", "replace")[:MAX_BODY_BYTES]
    header = (
        "received: %s\ndevice: %s\nkind: %s\nappVersion: %s\nbytes: %d\n%s\n"
        % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()), device, kind, app_version,
           len(payload), "-" * 60)
    )
    (directory / name).write_bytes(header.encode("utf-8") + payload)
    _trim(directory)
    return name


def _trim(directory):
    files = sorted(directory.glob("*.txt"))
    for stale in files[:-MAX_KEPT_FILES]:
        try:
            stale.unlink()
        except OSError:
            pass


def list_recent(data_dir, limit=20):
    """Newest uploads first, with their content (single-user volume, so it is fine to inline)."""
    directory = log_dir(data_dir)
    files = sorted(directory.glob("*.txt"), reverse=True)[:max(1, limit)]
    entries = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            text = "<unreadable: %s>" % exc
        entries.append({
            "name": path.name,
            "size": path.stat().st_size,
            "mtime": int(path.stat().st_mtime),
            "text": text[:MAX_BODY_BYTES],
        })
    return entries
