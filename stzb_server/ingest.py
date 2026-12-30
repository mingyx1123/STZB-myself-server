"""Ingest: decoded game payloads in, parsed battle rows out."""

import json

from . import parser
from . import store


def battle_object(msg_id, payload):
    """The `TbBattleReport` object inside a decoded battle body, or None.

    10 = `[0, [{battle}, …]]`, 92 = `[[{battle}, armyId, joinId, …], …]` — the same two shapes the
    parser handles, extracted here only for the field-sample probe.
    """
    try:
        if msg_id in (10, 0x0A) and isinstance(payload, list) and len(payload) > 1:
            body = payload[1]
            if isinstance(body, list) and body:
                body = body[0]
            return body if isinstance(body, dict) else None
        if msg_id in (92, 0x5C) and isinstance(payload, list) and payload:
            first = payload[0]
            if isinstance(first, list) and first and isinstance(first[0], dict):
                return first[0]
    except Exception:
        return None
    return None


def ingest_payloads(conn, items, season="", profile_id=""):
    """items: [{'msg_id': 92, 'payload': <decoded JSON>, 'source': 'optional name'}].

    The client sends the decoded body (plain/zlib/XOR already unwrapped) plus the message id;
    the field mapping happens here.
    """
    stats = {"received": 0, "parsed": 0, "inserted": 0, "duplicate": 0, "failed": 0, "errors": []}
    for item in items or []:
        stats["received"] += 1
        try:
            msg_id = int(item.get("msg_id") or 0)
        except (TypeError, ValueError):
            stats["failed"] += 1
            continue
        payload = item.get("payload")
        if not isinstance(payload, (list, dict)):
            stats["failed"] += 1
            if len(stats["errors"]) < 5:
                stats["errors"].append("payload for msg %s is %s, expected list/dict"
                                       % (msg_id, type(payload).__name__))
            continue
        try:
            records = parser.parse_payload(msg_id, payload, item.get("source") or "")
        except Exception as exc:                     # one bad body must not kill the batch
            stats["failed"] += 1
            if len(stats["errors"]) < 5:
                stats["errors"].append("parse msg %s: %r" % (msg_id, exc))
            continue
        stats["parsed"] += len(records)
        for record in records:
            try:
                if store.upsert_battle(conn, record, season=season, profile_id=profile_id):
                    stats["inserted"] += 1
                else:
                    stats["duplicate"] += 1
                if not record.get("atk_team_id") and not record.get("def_team_id"):
                    body = battle_object(msg_id, payload)
                    if body is not None:
                        store.save_battle_sample(conn, record, msg_id, item.get("source") or "",
                                                 season, json.dumps(body, ensure_ascii=False))
            except Exception as exc:
                stats["failed"] += 1
                if len(stats["errors"]) < 5:
                    stats["errors"].append("upsert battle %s: %r" % (record.get("battle_id"), exc))
    conn.commit()
    return stats
