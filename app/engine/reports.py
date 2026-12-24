"""What projects say about themselves, kept as ordinary checks below the check that asked for it."""
from __future__ import annotations

import json
import sqlite3

from app.checks.base import Result
from app.contract import Item, Report
from app.engine import history, status
from app.web import text

METRIC_EVERY = 300        # numbers from projects are kept every five minutes, so 50 of them stay small
KEEP_CHANGES = 90 * history.DAY
# A project that keeps inventing new names, or flips all the time, must not fill the disk.
KEEP_GONE, KEEP_NEWS, KEEP_FLIPS = 100, 200, 5000


def _said(item: Item, moment: int | None, now: int) -> Result:
    if moment and item.valid_for and now > moment + item.valid_for:
        return Result("unknown", "contract.old", {"at": moment})
    if item.key:
        return Result(item.status, item.key, item.args)
    args = {"text": item.message, "try": item.hint}
    key = "contract.said" if item.message else {"ok": "contract.item_ok", "unknown": "contract.item_unsure"}.get(item.status, "contract.item_bad")
    return Result(item.status, key, args if item.message else {"try": item.hint},
                  good_at=min(moment, now) if moment and item.status == "ok" else None)


def children(conn: sqlite3.Connection, check_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM checks WHERE parent_id = ? AND gone_at IS NULL ORDER BY position", (check_id,)).fetchall()


def _change(conn, project_id: int, now: int, kind: str, label: str) -> None:
    conn.execute("INSERT INTO project_changes (project_id, at, kind, label) VALUES (?, ?, ?, ?)", (project_id, now, kind, label))


def take(conn: sqlite3.Connection, parent, report: Report, now: int, confirm: bool = True) -> bool:
    """Take over a report. Returns whether a second try is wanted. Runs inside the caller's transaction."""
    first = conn.execute("SELECT 1 FROM reports WHERE check_id = ?", (parent["id"],)).fetchone() is None
    conn.execute("INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (parent["id"], now, report.version, report.description, report.summary, json.dumps(report.links), report.building, report.colour))
    # A project whose clock is wrong is still right about how long ago something was.
    skew = now - report.generated_at if report.generated_at else 0
    known = {c["key"]: c for c in conn.execute("SELECT * FROM checks WHERE parent_id = ?", (parent["id"],))}
    again, seen = False, set()
    for position, item in enumerate(report.checks):
        key, moment = f"{parent['key']}/{item.id}", item.checked_at + skew if item.checked_at else None
        config = json.dumps({"moment": moment, "valid_for": item.valid_for, "level": item.level})
        old = known.get(key)
        seen.add(key)
        conn.execute(
            "INSERT INTO checks (project_id, parent_id, key, type, label, affects, every, config, position) VALUES (?, ?, ?, 'reported', ?, ?, ?, ?, ?) "
            "ON CONFLICT (project_id, key) DO UPDATE SET label = excluded.label, affects = excluded.affects, every = excluded.every, "
            "config = excluded.config, position = excluded.position, gone_at = NULL",
            (parent["project_id"], parent["id"], key, item.label, item.affects or (text.t(f"{item.key}.affects") if text.has(f"{item.key}.affects") else ""), parent["every"], config, position))
        if not first and (old is None or old["gone_at"]):
            _change(conn, parent["project_id"], now, "check_new", item.label)
        check_id = conn.execute("SELECT id FROM checks WHERE project_id = ? AND key = ?", (parent["project_id"], key)).fetchone()[0]
        again |= status.settle(conn, check_id, _said(item, moment, now), now, confirm).retry
    for key, old in known.items():
        if key not in seen and not old["gone_at"]:
            conn.execute("UPDATE checks SET gone_at = ? WHERE id = ?", (now, old["id"]))
            status.forget(conn, old["id"], now, "paused")
            _change(conn, parent["project_id"], now, "check_gone", old["label"])
    _metrics(conn, parent, report, now, first)
    return again


def _metrics(conn, parent, report: Report, now: int, first: bool) -> None:
    known = {m["key"]: m["label"] for m in conn.execute("SELECT key, label FROM metrics WHERE check_id = ?", (parent["id"],))}
    conn.execute("DELETE FROM metrics WHERE check_id = ?", (parent["id"],))
    conn.executemany("INSERT INTO metrics VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(parent["id"], m.id, m.label, m.unit, m.value, m.high, i) for i, m in enumerate(report.metrics)])
    now_there = {m.id: m.label for m in report.metrics}
    if not first:
        for kind, names in (("metric_new", {k: v for k, v in now_there.items() if k not in known}),
                            ("metric_gone", {k: v for k, v in known.items() if k not in now_there})):
            for label in names.values():
                _change(conn, parent["project_id"], now, kind, label)
    history.record(conn, parent["id"], now - now % METRIC_EVERY, {f"m:{m.id}": (m.value, m.unit) for m in report.metrics})


def silence(conn: sqlite3.Connection, parent, now: int, confirm: bool = True) -> bool:
    """No usable report this time, so nothing it said before may stay green."""
    again = False
    for child in children(conn, parent["id"]):
        again |= status.settle(conn, child["id"], Result("unknown", "contract.no_news"), now, confirm).retry
    return again


def follow(conn: sqlite3.Connection, parent, in_time: bool, now: int) -> None:
    """For reports that are sent to us: they stay true until the next one is late, or their own time runs out."""
    if not in_time:
        silence(conn, parent, now, confirm=False)
        return
    for child in children(conn, parent["id"]):
        config = json.loads(child["config"])
        if config["moment"] and config["valid_for"] and now > config["moment"] + config["valid_for"]:
            status.settle(conn, child["id"], Result("unknown", "contract.old", {"at": config["moment"]}), now, confirm=False)
        else:
            conn.execute("UPDATE check_state SET last_run = ? WHERE check_id = ?", (now, child["id"]))


def tidy(conn: sqlite3.Connection, now: int) -> None:
    conn.execute("DELETE FROM project_changes WHERE at < ?", (now - KEEP_CHANGES,))
    for table, group, where, most in (("checks", "parent_id", "parent_id IS NOT NULL AND gone_at IS NOT NULL", KEEP_GONE),
                                      ("project_changes", "project_id", "1", KEEP_NEWS),
                                      ("series", "check_id", "key LIKE 'm:%' AND NOT EXISTS (SELECT 1 FROM metrics m "
                                       "WHERE m.check_id = series.check_id AND 'm:' || m.key = series.key)", KEEP_GONE)):
        conn.execute(f"DELETE FROM {table} WHERE id IN (SELECT id FROM (SELECT id, row_number() OVER "
                     f"(PARTITION BY {group} ORDER BY id DESC) AS n FROM {table} WHERE {where}) WHERE n > ?)", (most,))
    for (check_id,) in conn.execute("SELECT check_id FROM status_changes GROUP BY check_id HAVING count(*) > ?", (KEEP_FLIPS,)).fetchall():
        conn.execute("DELETE FROM status_changes WHERE check_id = ? AND id NOT IN (SELECT id FROM status_changes WHERE check_id = ? "
                     "ORDER BY id DESC LIMIT ?)", (check_id, check_id, KEEP_FLIPS))
    conn.execute("DELETE FROM file_history WHERE id NOT IN (SELECT id FROM file_history ORDER BY id DESC LIMIT 200)")
