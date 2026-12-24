"""Who did what and when, in plain words. Kept for a year."""
from __future__ import annotations

import json
import sqlite3
import time

KEEP = 365 * 86400


def note(conn: sqlite3.Connection, who: str, what: str, address: str = "", **args) -> None:
    """`what` is a key under act.* in the translation file. Never pass a secret or a private link."""
    conn.execute("INSERT INTO activity (at, who, what, args, address) VALUES (?, ?, ?, ?, ?)",
                 (int(time.time()), who, what, json.dumps(args), address))


def latest(conn: sqlite3.Connection, most: int = 200) -> list[dict]:
    return [{**dict(r), "args": json.loads(r["args"])}
            for r in conn.execute("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (most,))]


def tidy(conn: sqlite3.Connection, now: int) -> None:
    conn.execute("DELETE FROM activity WHERE at < ?", (now - KEEP,))
    conn.execute("DELETE FROM half_logins WHERE expires_at < ?", (now,))
