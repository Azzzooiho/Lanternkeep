"""The outside watcher: a service elsewhere that warns the owner when our signs of life stop. It gets nothing but those."""
from __future__ import annotations

import sqlite3
from urllib.parse import urlsplit

from app import db
from app.checks import net
from app.checks.base import address
from app.vault import Unreadable, Vault

EVERY, LATE = 60, 600
PAUSE = 600         # how long the signs of life stop for a test of the real alarm
SECRET = "outside"
STATE = ("outside_ok_at", "outside_error", "outside_failing", "outside_pause")


def save(conn: sqlite3.Connection, vault: Vault, url: str) -> None:
    remove(conn)
    db.put_setting(conn, SECRET, vault.seal(url, SECRET))


def remove(conn: sqlite3.Connection) -> None:
    conn.executemany("DELETE FROM settings WHERE name = ?", [(n,) for n in (SECRET, *STATE)])


def paused(conn: sqlite3.Connection, now: int) -> int:
    """Until when a test keeps us silent. Never longer than such a test takes, also when the clock was wrong."""
    until = int(db.setting(conn, "outside_pause", "0"))
    return until if now < until <= now + PAUSE else 0


def link(conn: sqlite3.Connection, vault: Vault) -> str:
    """The private link, or nothing if there is none that can be used."""
    sealed = db.setting(conn, SECRET)
    try:
        return vault.open(sealed, SECRET) if sealed else ""
    except Unreadable:
        return ""


def state(conn: sqlite3.Connection, vault: Vault, now: int) -> dict:
    is_set, usable = bool(db.setting(conn, SECRET)), link(conn, vault)
    ok_at, failing = (int(db.setting(conn, n, "0")) for n in ("outside_ok_at", "outside_failing"))
    problem = "unreadable" if is_set and not usable else db.setting(conn, "outside_error")
    return {"set": is_set, "ok_at": ok_at, "problem": problem, "pause": paused(conn, now),
            "late": bool(is_set and problem and (not usable or failing and now - failing >= LATE)), "host": urlsplit(usable).hostname if usable else ""}


async def ping(url: str) -> str:
    """Say "I'm alive". Returns what went wrong, or nothing."""
    try:
        address(url)
        reply = await net.fetch(url, 10, 200, {"User-Agent": "alive"})
    except (*net.TROUBLE, ValueError):
        return "offline"
    # healthchecks.io answers 200 to a wrong link too, and tells the truth only in the text.
    if reply.code in (404, 410) or b"not found" in reply.body.lower():
        return "wrong_link"
    return "" if 200 <= reply.code < 300 else "answer"


def note(conn: sqlite3.Connection, now: int, problem: str) -> None:
    if not db.setting(conn, SECRET):
        return  # it was removed while the call was on its way
    db.put_setting(conn, "outside_error", problem)
    if not problem:
        db.put_setting(conn, "outside_ok_at", now)
        db.put_setting(conn, "outside_failing", 0)
    elif db.setting(conn, "outside_failing", "0") == "0":
        db.put_setting(conn, "outside_failing", now)
