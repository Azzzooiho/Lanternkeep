"""Accounts, sessions, two-step login and login limits."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import os
import secrets
import sqlite3
import struct
import threading
from pathlib import Path

from argon2.exceptions import VerificationError
from argon2.low_level import Type, hash_secret, verify_secret

from app.vault import Unreadable, Vault

SESSION_LIFE = 60 * 86400
WINDOW = 15 * 60
MAX_FAILURES = 5          # per address, per window
MAX_FAILURES_TOTAL = 30   # from everywhere, per window
MIN_PASSWORD = 10
COOKIE = "tower_session"
HALF_COOKIE = "tower_half"
HALF_LIFE = 5 * 60
RECOVERY_CODES = 8
EASY = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # without characters that look alike
_PASSES, _MEMORY, _LANES = 3, 32 * 1024, 1
_one_at_a_time = threading.Lock()  # each check needs 32 MB, so never run several at once
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def hash_password(password: str) -> str:
    with _one_at_a_time:
        return hash_secret(password.encode(), secrets.token_bytes(16), _PASSES, _MEMORY, _LANES, 32, Type.ID).decode()


def check_password(password: str, stored: str) -> bool:
    if stored.startswith("$argon2id$"):
        with _one_at_a_time:
            try:
                return verify_secret(stored.encode(), password.encode(), Type.ID)
            except VerificationError:
                return False
    # Version 0.1 used scrypt. The next login replaces it.
    _, n, r, p, salt, digest = stored.split("$")
    with _one_at_a_time:
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), maxmem=2**26
        )
    return hmac.compare_digest(actual, base64.b64decode(digest))


_DUMMY = hash_password(secrets.token_hex(8))


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def too_many_attempts(conn: sqlite3.Connection, address: str, now: int) -> bool:
    here, everywhere = conn.execute(
        "SELECT coalesce(sum(address = ?), 0), count(*) FROM login_attempts WHERE at > ?",
        (address, now - WINDOW),
    ).fetchone()
    return here >= MAX_FAILURES or everywhere >= MAX_FAILURES_TOTAL


def wrong_try(conn: sqlite3.Connection, address: str, now: int) -> None:
    conn.execute("INSERT INTO login_attempts (address, at) VALUES (?, ?)", (address, now))


def check_login(conn: sqlite3.Connection, name: str, password: str, address: str, now: int) -> sqlite3.Row | None:
    """The user if name and password are right. Two-step login may still have to follow."""
    user = conn.execute("SELECT * FROM users WHERE name = ?", (name.strip(),)).fetchone()
    # Always do the slow check, so timing doesn't reveal whether the name exists.
    good = check_password(password, user["password_hash"] if user else _DUMMY)
    if not (user and good):
        wrong_try(conn, address, now)
        return None
    if not user["password_hash"].startswith("$argon2id$"):
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), user["id"]))
    return user


def finish_login(conn: sqlite3.Connection, user_id: int, address: str, now: int) -> str:
    conn.execute("DELETE FROM login_attempts WHERE address = ?", (address,))
    return new_session(conn, user_id, now)


def new_session(conn: sqlite3.Connection, user_id: int, now: int) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions VALUES (?, ?, ?, ?)", (digest(token), user_id, now, now + SESSION_LIFE)
    )
    return token


def user_for(conn: sqlite3.Connection, token: str | None, now: int) -> sqlite3.Row | None:
    if not token:
        return None
    return conn.execute(
        "SELECT u.id, u.name, u.totp_sealed <> '' AS two_step FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?", (digest(token), now),
    ).fetchone()


def log_out(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (digest(token),))


def set_password(conn: sqlite3.Connection, user_id: int, password: str) -> None:
    """Changing the password signs every device out."""
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), user_id))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM half_logins WHERE user_id = ?", (user_id,))


# --- the one-time code that protects the first account ---------------------------------------------


def easy_code(length: int = 8) -> str:
    letters = "".join(secrets.choice(EASY) for _ in range(length))
    return "-".join(letters[i:i + 4] for i in range(0, length, 4))


def same_code(typed: str, code: str) -> bool:
    """Capitals, spaces and dashes don't matter."""
    plain = "".join(c for c in typed.upper() if c.isalnum())
    return hmac.compare_digest(plain.encode(), code.replace("-", "").encode())


def setup_code(path: Path) -> str:
    """Made once and kept in a file only the app can read, until the first account exists."""
    try:
        with open(path, "x", encoding="ascii", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
            file.write(easy_code())
    except FileExistsError:
        pass
    return path.read_text(encoding="ascii").strip()


# --- two-step login: six digits from an app, as in RFC 6238 ----------------------------------------


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp(secret: str, step: int) -> str:
    mac = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[start:start + 4])[0] & 0x7FFFFFFF) % 10**6:06}"


def totp_step(secret: str, typed: str, now: int, after: int = 0) -> int | None:
    """Which half minute a code belongs to: now, or one earlier or later. Never one that was used before."""
    typed = "".join(typed.split())
    for step in (now // 30, now // 30 - 1, now // 30 + 1):
        if step > after and hmac.compare_digest(totp(secret, step).encode(), typed.encode()):
            return step
    return None


def turn_on_two_step(conn: sqlite3.Connection, vault: Vault, user_id: int, secret: str, step: int) -> list[str]:
    """Returns the recovery codes. They are kept scrambled, so this is the only time they can be shown."""
    codes = [easy_code(12) for _ in range(RECOVERY_CODES)]
    conn.execute("UPDATE users SET totp_sealed = ?, totp_step = ? WHERE id = ?", (vault.seal(secret, f"totp:{user_id}"), step, user_id))
    conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
    conn.executemany("INSERT INTO recovery_codes VALUES (?, ?)", [(user_id, digest(c.replace("-", ""))) for c in codes])
    return codes


def turn_off_two_step(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("UPDATE users SET totp_sealed = '', totp_step = 0 WHERE id = ?", (user_id,))
    conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))


def check_second_step(conn: sqlite3.Connection, vault: Vault, user: sqlite3.Row, typed: str, now: int) -> str:
    """How the code was right: "app" or "recovery". Empty when it is wrong. Each code works once."""
    plain = "".join(c for c in typed.upper() if c.isalnum())
    if len(plain) == 6:
        try:
            step = totp_step(vault.open(user["totp_sealed"], f"totp:{user['id']}"), plain, now, user["totp_step"])
        except Unreadable:
            return ""
        used = step and conn.execute("UPDATE users SET totp_step = ? WHERE id = ? AND totp_step < ?", (step, user["id"], step)).rowcount
        return "app" if used else ""
    used = conn.execute("DELETE FROM recovery_codes WHERE user_id = ? AND code_hash = ?", (user["id"], digest(plain))).rowcount
    return "recovery" if used else ""


def new_half_login(conn: sqlite3.Connection, user_id: int, now: int) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO half_logins VALUES (?, ?, ?)", (digest(token), user_id, now + HALF_LIFE))
    return token


def half_login(conn: sqlite3.Connection, token: str | None, now: int) -> sqlite3.Row | None:
    return conn.execute("SELECT u.* FROM half_logins h JOIN users u ON u.id = h.user_id WHERE h.token_hash = ? AND h.expires_at > ?",
                        (digest(token or ""), now)).fetchone()


def end_half_login(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM half_logins WHERE token_hash = ?", (digest(token),))


def is_local_address(address: str) -> bool:
    """This machine, the home network, or Tailscale."""
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_loopback or ip.is_private or ip.is_link_local or (ip.version == 4 and ip in TAILSCALE)
