"""From failing checks to problems a person can follow: one per cause. No clock, no network and no wording in here."""
from __future__ import annotations

import json
import sqlite3

from app import db
from app.engine.status import ORDER

WAIT = 60            # before a new problem is told, so related ones can join it and blips stay quiet
STEADY = 120         # how long everything must be fine before a problem is over
SHAKY, FLIPS = 1800, 3   # the same for something that keeps going up and down, and from how many times that counts
UNSURE = 1800        # "unknown" is a problem too, once it lasts
TOGETHER = 600       # failures this close to each other can have one cause
RECENT = 3600        # a problem that comes back this soon is the same kind of unstable
KEEP, KEEP_MESSAGES = 730 * 86400, 30 * 86400
LEVELS = ("off", "minor", "urgent")
# Unknown for a good reason: something the owner still has to do, or explained by another check.
NOT_YET = ("", "heartbeat.no_link", "heartbeat.waiting", "heartbeat.missed_maybe", "check.not_approved", "check.waiting", "contract.no_news")


def level_of(row) -> str:
    """How loud this is: the owner's choice, else what the project suggests, else down is urgent."""
    if row["alerts"] == "off":
        return "off"
    if row["status"] == "unknown":
        return "minor"
    return row["alerts"] or json.loads(row["config"]).get("level") or ("urgent" if row["status"] == "down" else "minor")


def needs(conn: sqlite3.Connection) -> dict[int, set[int]]:
    """For each project everything it depends on, also indirectly. A circle in the files does no harm."""
    direct: dict[int, set[int]] = {}
    for a, b in conn.execute("SELECT d.project_id, p.id FROM dependencies d JOIN projects p ON p.slug = d.needs WHERE p.state != 'archived'"):
        direct.setdefault(a, set()).add(b)
    found = {}
    for start in direct:
        todo, seen = list(direct[start]), set()
        while todo:
            at = todo.pop()
            if at not in seen:
                seen.add(at)
                todo += direct.get(at, ())
        found[start] = seen - {start}
    return found


def in_maintenance(conn: sqlite3.Connection, now: int, above: dict[int, set[int]] | None = None) -> set[int]:
    """Projects that may fail right now, with everything that depends on them."""
    chosen = {r[0] for r in conn.execute("SELECT project_id FROM maintenance WHERE started_at <= ? AND ends_at > ?", (now, now))}
    if not chosen:
        return set()
    if None in chosen:
        return {r[0] for r in conn.execute("SELECT id FROM projects")}
    above = needs(conn) if above is None else above
    return chosen | {p for p, up in above.items() if up & chosen}


def event(conn: sqlite3.Connection, incident: int, now: int, kind: str, row=None, **more) -> None:
    given = {"name": row["name"], "label": row["label"], "status": row["status"], "message": row["message"], "args": row["args"]} if row else {}
    given.update(more)
    conn.execute(f"INSERT INTO incident_events (incident_id, at, kind{''.join(', ' + k for k in given)}) VALUES (?, ?, ?{', ?' * len(given)})",
                 (incident, now, kind, *given.values()))


def look(conn: sqlite3.Connection, now: int) -> None:
    """Compare how things are with the problems that are known. Safe to repeat at any moment."""
    bad = {r["id"]: r for r in conn.execute(
        "SELECT c.id, c.project_id, c.type, c.label, c.affects, c.config, p.name, p.alerts, s.status, s.since, s.message, s.args "
        "FROM checks c JOIN projects p ON p.id = c.project_id JOIN check_state s ON s.check_id = c.id "
        "WHERE c.gone_at IS NULL AND p.state = 'active' AND s.status != 'ok'").fetchall()
        if r["status"] != "unknown" or r["message"] not in NOT_YET and now - r["since"] >= UNSURE}
    is_open = conn.execute("SELECT 1 FROM incidents WHERE ended_at IS NULL").fetchone()
    if bad or is_open:
        with db.transaction(conn):
            _look(conn, now, bad)


def _look(conn: sqlite3.Connection, now: int, bad: dict[int, sqlite3.Row]) -> None:
    above = needs(conn)
    calm = in_maintenance(conn, now, above)
    members = conn.execute("SELECT m.*, c.project_id, c.label, c.gone_at, p.name, p.state, s.status AS current FROM incident_checks m "
                           "JOIN incidents i ON i.id = m.incident_id JOIN checks c ON c.id = m.check_id JOIN projects p ON p.id = c.project_id "
                           "LEFT JOIN check_state s ON s.check_id = c.id WHERE i.ended_at IS NULL").fetchall()
    grown: set[int] = set()
    for m in members:
        row, incident = bad.get(m["check_id"]), m["incident_id"]
        if row and m["recovered_at"]:
            flips = conn.execute("UPDATE incidents SET flips = flips + 1 WHERE id = ? RETURNING flips", (incident,)).fetchall()[0][0]
            conn.execute("UPDATE incident_checks SET recovered_at = NULL, status = ? WHERE incident_id = ? AND check_id = ?", (row["status"], incident, m["check_id"]))
            if flips <= 20:  # after that it's clear, and the list has to stay readable
                event(conn, incident, now, "failed", row)
            if flips == FLIPS:
                event(conn, incident, now, "unstable")
            grown.add(incident)
        elif row and row["status"] != m["status"]:
            conn.execute("UPDATE incident_checks SET status = ? WHERE incident_id = ? AND check_id = ?", (row["status"], incident, m["check_id"]))
            event(conn, incident, now, "failed", row)
            grown.add(incident)
        elif not row and not m["recovered_at"]:
            left = m["gone_at"] or m["state"] != "active"
            if left or m["current"] == "ok":
                conn.execute("UPDATE incident_checks SET recovered_at = ? WHERE incident_id = ? AND check_id = ?", (now, incident, m["check_id"]))
                if conn.execute("SELECT flips FROM incidents WHERE id = ?", (incident,)).fetchone()[0] <= 20:
                    event(conn, incident, now, "left" if left else "recovered", name=m["name"], label=m["label"])
    known = {m["check_id"] for m in members}
    fresh: dict[int, list[sqlite3.Row]] = {}
    for check_id, row in bad.items():
        if check_id not in known and row["project_id"] not in calm:
            fresh.setdefault(row["project_id"], []).append(row)
    # What others depend on goes first, so they can join its problem.
    for project_id in sorted(fresh, key=lambda p: (len(above.get(p, set()) & set(fresh)), p)):
        rows = fresh[project_id]
        incident = _home_for(conn, now, project_id, rows, above)
        for row in rows:
            conn.execute("INSERT INTO incident_checks (incident_id, check_id, status, failed_at) VALUES (?, ?, ?, ?)",
                         (incident, row["id"], row["status"], min(row["since"], now)))
            event(conn, incident, min(row["since"], now), "failed", row)
        grown.add(incident)
    for incident in grown:
        _find_cause(conn, now, incident, bad, above)
    _raise_levels(conn, now, bad)
    _finish(conn, now, calm)


def _home_for(conn, now: int, project_id: int, rows: list, above: dict[int, set[int]]) -> int:
    """The open problem these failures belong to, or a new one."""
    near = conn.execute("SELECT m.incident_id, m.status, m.failed_at, c.project_id FROM incident_checks m JOIN incidents i ON i.id = m.incident_id "
                        "JOIN checks c ON c.id = m.check_id WHERE i.ended_at IS NULL AND m.recovered_at IS NULL ORDER BY m.failed_at, m.incident_id").fetchall()
    own = conn.execute("SELECT m.incident_id FROM incident_checks m JOIN incidents i ON i.id = m.incident_id JOIN checks c ON c.id = m.check_id "
                       "WHERE i.ended_at IS NULL AND c.project_id = ? ORDER BY m.incident_id", (project_id,)).fetchone()
    if own:
        return own[0]
    since = min(min(r["since"] for r in rows), now)
    for m in near:  # something it needs is broken. A small, old problem there is no explanation for something new
        if m["project_id"] in above.get(project_id, ()) and (m["status"] == "down" or since - m["failed_at"] < TOGETHER):
            return m["incident_id"]
    # Something that needs this one failed just before: then this is the cause, and separate problems become one.
    below = list(dict.fromkeys(m["incident_id"] for m in near if project_id in above.get(m["project_id"], ()) and since - m["failed_at"] < TOGETHER))
    if below:
        told = [i for i in below if _told(conn, i)]
        target = (told or below)[0]
        for other in below:
            if other != target and other not in told:  # one that was already told keeps its own ending
                conn.execute("UPDATE incident_checks SET incident_id = ? WHERE incident_id = ?", (target, other))
                conn.execute("UPDATE incident_events SET incident_id = ? WHERE incident_id = ?", (target, other))
                conn.execute("DELETE FROM incidents WHERE id = ?", (other,))
        return target
    again = conn.execute("SELECT max(i.flips) FROM incidents i JOIN incident_checks m ON m.incident_id = i.id WHERE i.ended_at > ? AND m.check_id IN "
                         f"({', '.join('?' * len(rows))})", (now - RECENT, *(r["id"] for r in rows))).fetchone()[0]
    first = _loudest(rows)
    return conn.execute("INSERT INTO incidents (opened_at, started_at, level, status, project_id, name, label, message, flips) VALUES (?, ?, 'off', ?, ?, ?, ?, ?, ?)",
                        (now, since, first["status"], project_id, first["name"], first["label"], first["message"],
                         0 if again is None else again + 1)).lastrowid


def _told(conn, incident: int) -> bool:
    return conn.execute("SELECT 1 FROM messages m JOIN deliveries d ON d.message_id = m.id WHERE m.incident_id = ? AND d.state != 'waiting'",
                        (incident,)).fetchone() is not None


def _loudest(rows: list):
    """The check that explains most. What a project says about one part tells more than its headline."""
    return min(rows, key=lambda r: (ORDER.index(r["status"]), r["type"] != "reported", r["id"]))


def _find_cause(conn, now: int, incident: int, bad: dict[int, sqlite3.Row], above: dict[int, set[int]]) -> None:
    rows = [(bad[m["check_id"]], m["failed_at"]) for m in conn.execute(
        "SELECT check_id, failed_at FROM incident_checks WHERE incident_id = ? AND recovered_at IS NULL", (incident,)).fetchall() if m["check_id"] in bad]
    if not rows:
        return
    there = {r["project_id"] for r, _ in rows}
    first = min(rows, key=lambda x: (len(above.get(x[0]["project_id"], set()) & there), x[1], x[0]["project_id"]))[0]["project_id"]
    lead = _loudest([r for r, _ in rows if r["project_id"] == first])
    old = conn.execute("SELECT project_id FROM incidents WHERE id = ?", (incident,)).fetchone()[0]
    conn.execute("UPDATE incidents SET project_id = ?, name = ?, label = ?, affects = ?, status = ?, message = ?, args = ?, "
                 "started_at = (SELECT min(failed_at) FROM incident_checks WHERE incident_id = incidents.id) WHERE id = ?",
                 (first, lead["name"], lead["label"], lead["affects"], lead["status"], lead["message"], lead["args"], incident))
    if old != first and len(there) > 1:
        event(conn, incident, now, "cause", name=lead["name"])


def _raise_levels(conn, now: int, bad: dict[int, sqlite3.Row]) -> None:
    """A problem gets louder when it gets worse, never softer. An urgent one is told, once."""
    channels = [r[0] for r in conn.execute("SELECT name FROM channels ORDER BY name")]
    for i in conn.execute("SELECT id, level FROM incidents WHERE ended_at IS NULL").fetchall():
        found = [level_of(bad[m[0]]) for m in conn.execute("SELECT check_id FROM incident_checks WHERE incident_id = ? AND recovered_at IS NULL", (i["id"],)) if m[0] in bad]
        level = max([i["level"], *found], key=LEVELS.index)
        if level != i["level"]:
            conn.execute("UPDATE incidents SET level = ? WHERE id = ?", (level, i["id"]))
        if level == "urgent" and found and channels and not conn.execute("SELECT 1 FROM messages WHERE incident_id = ? AND kind = 'start'", (i["id"],)).fetchone():
            _queue(conn, "start", i["id"], now, now + WAIT, channels)


def _queue(conn, kind: str, incident: int | None, now: int, due: int, channels: list[str], body: str = "[]") -> None:
    message = conn.execute("INSERT INTO messages (kind, incident_id, created_at, due_at, body) VALUES (?, ?, ?, ?, ?)", (kind, incident, now, due, body)).lastrowid
    conn.executemany("INSERT INTO deliveries (message_id, channel) VALUES (?, ?)", [(message, c) for c in channels])


def _finish(conn, now: int, calm: set[int]) -> None:
    for i in conn.execute("SELECT i.*, max(m.recovered_at) AS fine_since, sum(m.recovered_at IS NULL) AS failing FROM incidents i "
                          "LEFT JOIN incident_checks m ON m.incident_id = i.id WHERE i.ended_at IS NULL GROUP BY i.id").fetchall():
        fine_since = i["fine_since"] or now
        if i["failing"] or now - fine_since < (SHAKY if i["flips"] >= FLIPS else STEADY):
            continue
        conn.execute("UPDATE incidents SET ended_at = ? WHERE id = ?", (fine_since, i["id"]))
        event(conn, i["id"], fine_since, "ended")
        # Nobody has to hear about something that was over before it could be told.
        if fine_since - i["opened_at"] < WAIT or i["project_id"] in calm:
            conn.execute("UPDATE deliveries SET state = 'dropped', at = ? WHERE state = 'waiting' AND message_id IN "
                         "(SELECT id FROM messages WHERE incident_id = ?)", (now, i["id"]))
        told = [r[0] for r in conn.execute("SELECT d.channel FROM deliveries d JOIN messages m ON m.id = d.message_id "
                                           "WHERE m.incident_id = ? AND m.kind = 'start' AND d.state != 'dropped' ORDER BY d.channel", (i["id"],))]
        if told:
            _queue(conn, "end", i["id"], now, now, told)


def tidy(conn: sqlite3.Connection, now: int) -> None:
    conn.execute("DELETE FROM incidents WHERE ended_at < ?", (now - KEEP,))
    conn.execute("DELETE FROM messages WHERE created_at < ? AND id NOT IN (SELECT message_id FROM deliveries WHERE state IN ('waiting', 'sending')) "
                 "AND (incident_id IS NULL OR incident_id IN (SELECT id FROM incidents WHERE ended_at IS NOT NULL))", (now - KEEP_MESSAGES,))
    conn.execute("DELETE FROM maintenance WHERE ends_at < ?", (now - KEEP_MESSAGES,))


def moments() -> tuple[tuple[str, str], ...]:
    """Where moments are kept, for when the clock turns out to have been ahead."""
    return (("incidents", "opened_at"), ("incidents", "started_at"), ("incidents", "ended_at"), ("incident_checks", "failed_at"),
            ("incident_checks", "recovered_at"), ("incident_events", "at"), ("messages", "created_at"), ("messages", "due_at"),
            ("channels", "sent_at"), ("channels", "failing_since"), ("channels", "next_at"))
