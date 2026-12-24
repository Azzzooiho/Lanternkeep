"""The power log. A UPS knows exactly; without one, everything here is an estimate from who was off and who stopped tidily."""
from __future__ import annotations

import json
import sqlite3
import time

MOMENTS = (("power_events", "started_at"), ("power_events", "ended_at"), ("power_events", "back_at"))
SOON = 300         # seconds between the host and this machine starting
RECENT = 7 * 86400

# What an event is called: "cut" (the power or the whole host failed), "machine" (only this machine was cut off),
# "restart" (switched off tidily) or "unsure" (cut off, and nobody can say whether the host was too).


def restarted(conn: sqlite3.Connection, last: int, booted_at: int, now: int, clean: bool) -> None:
    """This machine started again since the last sign of life."""
    before = [r[0] for r in conn.execute("SELECT s.check_id FROM check_state s JOIN checks c ON c.id = s.check_id JOIN projects p ON p.id = c.project_id "
                                         "WHERE s.status = 'ok' AND c.gone_at IS NULL AND p.state = 'active' ORDER BY 1")]
    going = conn.execute("SELECT id FROM power_events WHERE source = 'ups' AND ended_at IS NULL").fetchone()
    if going:  # the UPS already noticed, and tells when the power is back
        conn.execute("UPDATE power_events SET back_at = ?, before = ? WHERE id = ?", (now, json.dumps(before), going[0]))
        return
    conn.execute("INSERT INTO power_events (started_at, ended_at, back_at, kind, source, before) VALUES (?, ?, ?, ?, 'estimate', ?)",
                 (last, booted_at, now, "restart" if clean else "unsure", json.dumps(before)))


def learn(conn: sqlite3.Connection, facts: dict, now: int) -> None:
    """Something that knows more about the power reports in."""
    if "on_battery" in facts:
        _ups(conn, facts["on_battery"], now)
    if "host_booted_at" in facts:
        booted, clean = facts["host_booted_at"], facts.get("host_clean")
        if clean is None:
            return  # the host doesn't remember how it stopped, so it stays unsure
        for e in conn.execute("SELECT * FROM power_events WHERE source = 'estimate' AND host_known = 0 AND started_at > ?", (now - RECENT,)).fetchall():
            if e["started_at"] - 60 <= booted <= e["ended_at"] + SOON:  # the host was off as well
                kind = "restart" if clean or e["kind"] == "restart" else "cut"
                conn.execute("UPDATE power_events SET kind = ?, ended_at = ?, host_known = 1 WHERE id = ?", (kind, max(e["started_at"], min(booted, e["ended_at"])), e["id"]))
            elif booted < e["started_at"]:
                conn.execute("UPDATE power_events SET kind = ?, host_known = 1 WHERE id = ?", ("machine" if e["kind"] == "unsure" else e["kind"], e["id"]))


def _ups(conn: sqlite3.Connection, on_battery: bool, now: int) -> None:
    going = conn.execute("SELECT id FROM power_events WHERE source = 'ups' AND ended_at IS NULL").fetchone()
    if on_battery and not going:
        conn.execute("INSERT INTO power_events (started_at, kind, source, host_known) VALUES (?, 'cut', 'ups', 1)", (now,))
    elif going and not on_battery:
        conn.execute("UPDATE power_events SET ended_at = ? WHERE id = ?", (now, going[0]))


def latest(conn: sqlite3.Connection, most: int = 20) -> list[dict]:
    return [{**dict(r), "length": max(0, (r["ended_at"] or int(time.time())) - r["started_at"])}
            for r in conn.execute("SELECT * FROM power_events ORDER BY started_at DESC, id DESC LIMIT ?", (most,))]


def months(conn: sqlite3.Connection, most: int = 12) -> list[dict]:
    """Power cuts per month, newest first. An event belongs to the month it started in."""
    found: dict[tuple[int, int], dict] = {}
    for r in conn.execute("SELECT * FROM power_events WHERE kind = 'cut' ORDER BY started_at DESC"):
        when = time.localtime(r["started_at"])
        one = found.setdefault((when.tm_year, when.tm_mon), {"year": when.tm_year, "month": when.tm_mon, "n": 0, "length": 0, "estimate": False})
        one["n"] += 1
        one["length"] += max(0, (r["ended_at"] or int(time.time())) - r["started_at"])
        one["estimate"] |= r["source"] == "estimate"
    return list(found.values())[:most]


def came_back(conn: sqlite3.Connection, event: dict) -> dict[str, list[dict]]:
    """What worked before this event, and how each of those is now."""
    ids = json.loads(event["before"])[:500]
    rows = conn.execute(f"SELECT c.label, p.name, p.slug, s.status, s.last_run, c.gone_at, p.state FROM checks c JOIN projects p ON p.id = c.project_id "
                        f"JOIN check_state s ON s.check_id = c.id WHERE c.id IN ({', '.join('?' * len(ids))}) ORDER BY p.name COLLATE NOCASE, c.position", ids).fetchall()
    found: dict[str, list[dict]] = {"back": [], "not": [], "waiting": []}
    for r in rows:
        if r["gone_at"] or r["state"] != "active":
            continue
        fresh = r["last_run"] and event["back_at"] and r["last_run"] >= event["back_at"]
        found["waiting" if not fresh else "back" if r["status"] == "ok" else "not"].append(dict(r))
    return found
