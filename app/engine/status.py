"""From single results to a status you can trust. No clock and no network in here."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from app.checks.base import Result

RETRY_AFTER = 10  # seconds until the second try
ORDER = ("down", "degraded", "unknown", "ok")


@dataclass(frozen=True)
class Settled:
    changed: bool
    retry: bool


def settle(conn: sqlite3.Connection, check_id: int, result: Result, now: int, confirm: bool = True) -> Settled:
    """Store a result. A change is believed only when two results in a row agree that something changed."""
    old = conn.execute("SELECT * FROM check_state WHERE check_id = ?", (check_id,)).fetchone()
    if old is None:
        conn.execute("INSERT INTO check_state (check_id, since) VALUES (?, ?)", (check_id, now))
        old = conn.execute("SELECT * FROM check_state WHERE check_id = ?", (check_id,)).fetchone()
    good = result.good_at or (now if result.status == "ok" else old["last_good"])
    streak = old["streak"] + 1 if result.status != old["status"] else 0
    first_good = old["status"] == "unknown" and result.status == "ok"
    if streak == 1 and confirm and not first_good:
        # Keep the old words too: "answered in 20 ms" next to a problem would confuse.
        conn.execute("UPDATE check_state SET streak = 1, last_run = ?, last_good = ? WHERE check_id = ?", (now, good, check_id))
        return Settled(False, True)
    changed = result.status != old["status"]
    args = json.dumps(result.args)
    conn.execute(
        "UPDATE check_state SET status = ?, since = ?, last_run = ?, last_good = ?, message = ?, args = ?, detail = ?, streak = 0 "
        "WHERE check_id = ?",
        (result.status, now if changed else old["since"], now, good, result.message, args, result.detail[:500], check_id))
    if changed:
        conn.execute("INSERT INTO status_changes (check_id, at, status, message, args) VALUES (?, ?, ?, ?, ?)",
                     (check_id, now, result.status, result.message, args))
    return Settled(changed, False)


def forget(conn: sqlite3.Connection, check_id: int, now: int, status: str) -> None:
    """Start over: after a pause, or when the check now looks at something else."""
    conn.execute("DELETE FROM check_state WHERE check_id = ?", (check_id,))
    last = conn.execute("SELECT status FROM status_changes WHERE check_id = ? ORDER BY id DESC LIMIT 1", (check_id,)).fetchone()
    if last and last[0] != status:
        conn.execute("INSERT INTO status_changes (check_id, at, status) VALUES (?, ?, ?)", (check_id, now, status))


@dataclass(frozen=True)
class Shown:
    status: str
    message: str
    args: dict
    detail: str
    since: int | None
    last_good: int | None
    last_run: int | None
    trying_again: bool = False


def shown(row, now: int, every: int) -> Shown:
    """What may be claimed right now. An old result is never shown as today's truth."""
    if row["status"] is None or row["last_run"] is None:
        return Shown("unknown", "check.waiting", {}, "", None, None, None)
    if now - row["last_run"] > max(2 * every + 60, 120) or row["last_run"] > now + 60:
        return Shown("unknown", "check.stale", {"at": row["last_run"]}, row["detail"], row["last_run"], row["last_good"], row["last_run"])
    return Shown(row["status"], row["message"] or "check.waiting", json.loads(row["args"]), row["detail"], row["since"], row["last_good"],
                 row["last_run"], row["streak"] > 0)


def worst(statuses: list[str]) -> str:
    return min(statuses, key=ORDER.index, default="unknown")
