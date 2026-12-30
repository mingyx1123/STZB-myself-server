"""Load stzb_watcher's battle parser the way this server used to (M1), for parity comparisons.

Two details matter, and getting them wrong makes a comparison lie:

* the watcher's own `HERO_NAMES` covers 393 hero ids from `hero_scraper/output/heroes.json`;
* `watcher_bridge.py` merged `hero_table.csv` (2,077 ids) into that table at import time, so the
  server used the *union*. Comparing against the un-merged module would report a false difference
  for every hero that only the CSV knows.

The module is imported from the checkout, so nothing here ships with the server.
"""

import csv
import os
import sys

_module = None
_error = ""


def load(watcher_dir):
    """The merged reference module, or None. `error()` explains a refused load."""
    global _module, _error
    if _module is not None or _error:
        return _module
    if not os.path.isdir(watcher_dir):
        _error = "no stzb_watcher checkout at %s" % watcher_dir
        return None
    if watcher_dir not in sys.path:
        sys.path.insert(0, watcher_dir)
    try:
        import realtime_writer  # noqa: E402
    except Exception as exc:  # pragma: no cover - environment dependent
        _error = "could not import the reference parser: %r" % (exc,)
        return None
    merge_hero_table(realtime_writer, watcher_dir)
    _module = realtime_writer
    return _module


def error():
    return _error


def merge_hero_table(module, watcher_dir):
    """Add the ids only hero_table.csv knows, exactly as the old watcher_bridge did."""
    names = getattr(module, "HERO_NAMES", None)
    if names is None:
        return 0
    path = os.path.join(watcher_dir, "data", "intelligence", "client-9.2.2", "hero_table.csv")
    added = 0
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                hero_id = str(row.get("heroid") or "").strip()
                name = (row.get("name") or "").strip()
                if hero_id and name and hero_id not in names:
                    names[hero_id] = name
                    added += 1
    except OSError:
        return 0
    return added
