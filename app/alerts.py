"""Telling the owner: puts problems in words and sends each of them once, also after a restart or without internet."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import time

from app import db
from app.channels import channels
from app.channels.base import Message, NotSent
from app.engine import incidents
from app.vault import Unreadable, Vault
from app.web import text

log = logging.getLogger("app.alerts")
DEFAULTS = {"alert_quiet": "1", "alert_quiet_from": "22:00", "alert_quiet_to": "08:00", "alert_break": "1", "alert_digest": "09:00"}
HELD = 300          # sending failed for this long: explain why the messages come late
TOO_OLD = 3 * 86400
MOST = 20


def option(conn: sqlite3.Connection, name: str) -> str:
    return db.setting(conn, name, DEFAULTS[name])


def minutes(clock: str) -> int:
    """"08:30" as minutes since midnight, or ValueError."""
    found = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", clock.strip())
    if not found:
        raise ValueError(clock)
    return int(found[1]) * 60 + int(found[2])


def _today(now: int) -> tuple[str, int]:
    when = time.localtime(now)
    return time.strftime("%Y-%m-%d", when), when.tm_hour * 60 + when.tm_min


def is_quiet(conn: sqlite3.Connection, now: int) -> bool:
    if option(conn, "alert_quiet") != "1":
        return False
    start, end, at = minutes(option(conn, "alert_quiet_from")), minutes(option(conn, "alert_quiet_to")), _today(now)[1]
    return start <= at < end if start <= end else at >= start or at < end


# --- settings ---------------------------------------------------------------------------------------


def save(conn: sqlite3.Connection, vault: Vault, name: str, config: dict) -> None:
    sealed = vault.seal(json.dumps(config), f"channel:{name}")
    conn.execute("INSERT INTO channels (name, sealed) VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET sealed = excluded.sealed, "
                 "failing_since = NULL, error = '', tries = 0, next_at = 0", (name, sealed))


def remove(conn: sqlite3.Connection, name: str) -> None:
    with db.transaction(conn):
        conn.execute("DELETE FROM channels WHERE name = ?", (name,))
        conn.execute("UPDATE deliveries SET state = 'dropped' WHERE channel = ? AND state = 'waiting'", (name,))


def settings_of(conn: sqlite3.Connection, vault: Vault, name: str) -> dict | None:
    row = conn.execute("SELECT sealed FROM channels WHERE name = ?", (name,)).fetchone()
    return json.loads(vault.open(row["sealed"], f"channel:{name}")) if row else None


# --- words ------------------------------------------------------------------------------------------


def hide(words: str) -> str:
    """No addresses in a message that goes through someone else's service, whatever a project wrote."""
    return re.sub(r"https?://\S+|\b\d{1,3}(?:\.\d{1,3}){3}\b(?::\d+)?|(?i:(?<![\w:])(?:[0-9a-f]{0,4}:){3,7}[0-9a-f]{0,4})(?![\w:])", "…", words)


def _what(i) -> str:
    key = f"{i['message']}.alert" if text.has(f"{i['message']}.alert") else i["message"]
    return text.say(key, json.loads(i["args"]))


def others(conn: sqlite3.Connection, i) -> list[str]:
    """The other projects this problem touched."""
    return [r[0] for r in conn.execute("SELECT DISTINCT p.name FROM incident_checks m JOIN checks c ON c.id = m.check_id JOIN projects p ON p.id = c.project_id "
                                       "WHERE m.incident_id = ? AND p.id != ? ORDER BY p.name COLLATE NOCASE", (i["id"], i["project_id"] or 0))]


def names(found: list[str]) -> str:
    return ", ".join(found) if len(found) <= 5 else text.t("alert.and_more", names=", ".join(found[:4]), n=len(found) - 4)


def _lasted(i) -> str:
    return text.spell(max(0, (i["ended_at"] or i["started_at"]) - i["started_at"]))


def _started(conn, i) -> Message:
    hint, too = f"{i['message']}.try", others(conn, i)
    lines = [f"{i['label']}: {_what(i)}"]
    if i["affects"]:
        lines.append(text.t("alert.affects", what=i["affects"]))
    if too:
        lines.append(text.t("alert.others", names=names(too)))
    if i["flips"] >= incidents.FLIPS:
        lines.append(text.t("alert.unstable"))
    if text.has(hint) and (tip := text.say(hint, json.loads(i["args"]))):
        lines.append(text.t("alert.try", what=tip))
    lines.append(text.t("alert.since", when=text.exact(i["started_at"])))
    return Message(hide(text.t(f"alert.start.{i['status']}", name=i["name"])), tuple(map(hide, lines)), i["status"] if i["status"] in ("down", "degraded") else "info")


def _line(i, kinds: set[str]) -> str:
    kind = "both" if {"start", "end"} <= kinds else "end" if "end" in kinds or i["ended_at"] else "start"
    return hide(text.t(f"alert.line.{kind}", name=i["name"], what=f"{i['label']}: {_what(i)}", span=_lasted(i), when=text.exact(i["started_at"]),
                       until=text.exact(i["ended_at"])))


def compose(conn: sqlite3.Connection, due: list, late_since: int | None, now: int) -> Message:
    """One message for everything that has to be told now."""
    kinds: dict[int, set[str]] = {}
    digest: list[int] = []
    for m in due:
        if m["kind"] == "digest":
            digest += json.loads(m["body"])
        else:
            kinds.setdefault(m["incident_id"], set()).add(m["kind"])
    found = {i["id"]: i for i in conn.execute(f"SELECT * FROM incidents WHERE id IN ({', '.join('?' * len({*kinds, *digest}))}) ORDER BY started_at", (*{*kinds, *digest},))}
    told, small = [i for i in found.values() if i["id"] in kinds], [i for i in found.values() if i["id"] in digest and i["id"] not in kinds]
    late = [text.t("alert.late", since=text.exact(late_since), until=text.exact(now))] if late_since else []
    if len(told) == 1 and not small:
        i, kind = told[0], kinds[told[0]["id"]]
        if kind == {"start"}:
            message = _started(conn, i)
            return Message(message.title, (*late, *message.lines), message.mood)
        title = hide(text.t("alert.end", name=i["name"]))
        lines = [text.t("alert.lasted", span=_lasted(i), when=text.exact(i["started_at"]), until=text.exact(i["ended_at"]))]
        if kind == {"start", "end"}:
            lines.insert(0, f"{i['label']}: {_what(i)}")
        return Message(title, tuple(map(hide, (*late, *lines))), "ok")
    lines = [_line(i, kinds[i["id"]]) for i in told] + [_line(i, set()) for i in small]
    if len(lines) > MOST:
        lines = [*lines[:MOST], text.t("alert.more", n=len(lines) - MOST)]
    if told:
        going = [i["status"] for i in told if not i["ended_at"]]
        mood = "ok" if not going else "down" if "down" in going else "degraded"
        return Message(text.t("alert.many", n=len(told)), (*late, *lines), mood)
    return Message(text.t("alert.digest", n=len(small)), (*late, *lines), "info", quiet=True)


# --- what and when ----------------------------------------------------------------------------------


def after_start(conn: sqlite3.Connection, vault: Vault | None, now: int) -> None:
    """A message that was on its way when the app stopped may have arrived, so it isn't sent again."""
    conn.execute("UPDATE deliveries SET state = 'unsure' WHERE state = 'sending'")
    for (name,) in conn.execute("SELECT name FROM channels").fetchall() if vault else ():
        try:
            settings_of(conn, vault, name)
        except Unreadable:  # after a move to another machine. Say so now, not when the first message fails
            conn.execute("UPDATE channels SET failing_since = coalesce(failing_since, ?), error = 'unreadable' WHERE name = ?", (now, name))


def daily(conn: sqlite3.Connection, now: int) -> None:
    """Once a day, put small problems in one message. Nothing new means no message."""
    day, at = _today(now)
    last = db.setting(conn, "alert_digest_day")
    if last == day or last and at < minutes(option(conn, "alert_digest")):
        return
    since = min(int(db.setting(conn, "alert_digest_from", str(now))), now)
    with db.transaction(conn):
        db.put_setting(conn, "alert_digest_day", day)
        db.put_setting(conn, "alert_digest_from", now)
        found = [r[0] for r in conn.execute("SELECT id FROM incidents WHERE level = 'minor' AND (opened_at >= ? OR ended_at >= ?) ORDER BY started_at", (since, since))]
        ways = [r[0] for r in conn.execute("SELECT name FROM channels")]
        if found and ways and last:
            incidents._queue(conn, "digest", None, now, now, ways, json.dumps(found))


def due(conn: sqlite3.Connection, name: str, now: int) -> list:
    """What this channel should tell right now."""
    found = conn.execute(
        "SELECT m.*, i.project_id, i.ended_at, (SELECT count(*) FROM incident_checks c WHERE c.incident_id = i.id AND c.recovered_at IS NULL) AS failing "
        "FROM deliveries d JOIN messages m ON m.id = d.message_id LEFT JOIN incidents i ON i.id = m.incident_id "
        "WHERE d.channel = ? AND d.state = 'waiting' AND m.due_at <= ? ORDER BY m.id", (name, now)).fetchall()
    if not found:
        return []
    quiet, breaks, calm = is_quiet(conn, now), option(conn, "alert_break") == "1", incidents.in_maintenance(conn, now)
    return [m for m in found if not (
        quiet and (m["kind"] == "digest" or not breaks)
        or m["kind"] == "start" and not m["ended_at"] and (not m["failing"] or m["project_id"] in calm))]  # perhaps already over: wait and see


def waiting(conn: sqlite3.Connection, now: int) -> list[str]:
    """The channels that have something to send and may try."""
    return [r[0] for r in conn.execute("SELECT DISTINCT c.name FROM channels c JOIN deliveries d ON d.channel = c.name JOIN messages m ON m.id = d.message_id "
                                       "WHERE d.state = 'waiting' AND m.due_at <= ? AND c.next_at <= ?", (now, now)).fetchall() if r[0] in channels()]


async def send_due(conn: sqlite3.Connection, vault: Vault, name: str, clock=time.time) -> None:
    now = int(clock())
    conn.execute("UPDATE deliveries SET state = 'dropped', at = ? WHERE state = 'waiting' AND message_id IN (SELECT id FROM messages WHERE created_at < ?)", (now, now - TOO_OLD))
    found, row = due(conn, name, now), conn.execute("SELECT * FROM channels WHERE name = ?", (name,)).fetchone()
    if not found or not row:
        return
    late = row["failing_since"] if row["failing_since"] and now - row["failing_since"] >= HELD else None
    try:
        config = settings_of(conn, vault, name)
    except Unreadable:
        _result(conn, name, found, now, NotSent("unreadable", lasting=True))
        return
    try:
        message = compose(conn, found, late, now)
    except Exception:  # a mistake in the wording may not keep a problem secret
        log.exception("A message could not be put in words")
        message = Message(text.t("alert.many", n=len(found)), (text.t("alert.plain"),))
    _mark(conn, name, found, "sending", now)
    problem = None
    try:
        await channels()[name].send(config, message)
    except NotSent as exc:
        problem = exc
    except Exception:
        log.exception("Sending through %s failed in an unexpected way", name)
        problem = NotSent("unsure", unsure=True)
    _result(conn, name, found, int(clock()), problem)


def _mark(conn, name: str, found: list, state: str, now: int) -> None:
    conn.executemany("UPDATE deliveries SET state = ?, at = ? WHERE channel = ? AND message_id = ?", [(state, now, name, m["id"]) for m in found])


def _result(conn, name: str, found: list, now: int, problem: NotSent | None) -> None:
    with db.transaction(conn):
        if problem is None or problem.unsure:
            _mark(conn, name, found, "unsure" if problem else "sent", now)
            conn.execute("UPDATE channels SET sent_at = ?, failing_since = NULL, error = ?, tries = 0, next_at = 0 WHERE name = ?", (now, problem.code if problem else "", name))
            for incident in {m["incident_id"] for m in found if m["kind"] == "start"}:
                incidents.event(conn, incident, now, "told" if problem is None else "told_maybe", who=name)
            return
        _mark(conn, name, found, "waiting", now)
        tries = conn.execute("SELECT tries FROM channels WHERE name = ?", (name,)).fetchone()
        if tries:
            pause = max(problem.wait, 3600 if problem.lasting else min(600, 30 * 2 ** min(tries[0], 5)))
            conn.execute("UPDATE channels SET failing_since = coalesce(failing_since, ?), error = ?, tries = tries + 1, next_at = ? WHERE name = ?",
                         (now, problem.code, now + pause, name))


async def test(conn: sqlite3.Connection, vault: Vault, name: str, now: int) -> str:
    """Send a test at once. Returns what went wrong, or nothing."""
    try:
        config = settings_of(conn, vault, name)
        await channels()[name].send(config, Message(text.t("alert.test.title"), (text.t("alert.test.body"),), "ok"))
    except Unreadable:
        return "unreadable"
    except NotSent as exc:
        return exc.code
    conn.execute("UPDATE channels SET sent_at = ?, error = '', tries = 0, next_at = 0 WHERE name = ?", (now, name))
    return ""
