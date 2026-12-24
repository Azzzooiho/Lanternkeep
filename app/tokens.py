"""Tokens for status pages. Encrypted, and tied to one address: a token never travels to another machine."""
from __future__ import annotations

import sqlite3

from app.vault import Unreadable, Vault


def _purpose(check_id: int, target: tuple[str, int]) -> str:
    return f"token:{check_id}:{target[0]}:{target[1]}"


def put(conn: sqlite3.Connection, vault: Vault, check_id: int, target: tuple[str, int], token: str) -> None:
    conn.execute("INSERT OR REPLACE INTO tokens VALUES (?, ?)", (check_id, vault.seal(token, _purpose(check_id, target))))


def drop(conn: sqlite3.Connection, check_id: int) -> None:
    conn.execute("DELETE FROM tokens WHERE check_id = ?", (check_id,))


def get(conn: sqlite3.Connection, vault: Vault, check_id: int, target: tuple[str, int] | None) -> tuple[str, bool]:
    """The token, and whether there is one that can't be used: from another machine, or for another address."""
    row = conn.execute("SELECT sealed FROM tokens WHERE check_id = ?", (check_id,)).fetchone()
    if not row or not target:
        return "", False
    try:
        return vault.open(row["sealed"], _purpose(check_id, target)), False
    except Unreadable:
        return "", True


def clean(typed: str) -> str | None:
    """A token as it may go into a request, or None if it can't be one."""
    token = typed.strip()
    return token if len(token) <= 500 and all(33 <= ord(c) <= 126 for c in token) else None
