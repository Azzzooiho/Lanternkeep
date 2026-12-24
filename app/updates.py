"""New versions: is there one, what is new, and asking the helper to install it.

This part has no rights to change the program. It can only knock on the helper's door and say "stable" or "test".
The helper looks up, downloads and checks the newest version by itself, so nothing said here is ever trusted.
"""
from __future__ import annotations

import json
import re
import socket
import sqlite3
import time
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import httpx

from app import activity, db
from app.config import REPO, USER_AGENT, VERSION, Config

API = "https://api.github.com"
DAY = 86400
MOST_BYTES = 1024 * 1024
NUMBER = re.compile(r"(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-([0-9A-Za-z]{1,16}(?:\.[0-9A-Za-z]{1,16}){0,3}))?")
OPTIONS = {"update_look": "1", "update_auto": "0", "update_test": "0"}
PHASES = ("checking", "installing", "undoing", "done", "current", "failed", "undone")
BUSY = ("checking", "installing", "undoing")
NIGHT = 4  # o'clock


class NoHelper(Exception):
    """The helper isn't installed or doesn't answer."""


def order(version: str) -> tuple:
    """Sorts versions. A test version comes before the version it leads to."""
    found = NUMBER.fullmatch(version)
    if not found:
        raise ValueError(version)
    test = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in found[4].split(".")) if found[4] else ()
    return (int(found[1]), int(found[2]), int(found[3]), 0 if test else 1, test)


def option(conn: sqlite3.Connection, name: str) -> bool:
    return db.setting(conn, name, OPTIONS[name]) == "1"


@dataclass(frozen=True)
class Release:
    version: str
    notes: str


def newest(replies: list, test: bool) -> Release | None:
    found = []
    for item in replies:
        version = str(item.get("tag_name", "")).removeprefix("v") if isinstance(item, dict) else ""
        if NUMBER.fullmatch(version) and not item.get("draft") and (test or not (item.get("prerelease") or "-" in version)):
            found.append(Release(version, str(item.get("body") or "")[:20000]))
    return max(found, key=lambda r: order(r.version), default=None)


def look(conn: sqlite3.Connection, now: int, api: str = API) -> None:
    """Ask GitHub for the newest version and remember the answer. Sends nothing about this homelab."""
    problem, release = "", None
    try:
        with httpx.Client(timeout=10, follow_redirects=True, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}) as client:
            with client.stream("GET", f"{api}/repos/{REPO}/releases?per_page=20") as reply:
                body = b""
                for piece in reply.iter_bytes():
                    body += piece
                    if len(body) > MOST_BYTES:
                        raise ValueError("too big")
        if reply.status_code == 404:
            problem = "nothing_published"
        elif reply.status_code in (403, 429):
            problem = "too_often"
        elif reply.status_code != 200:
            problem = "github"
        else:
            answer = json.loads(body)
            release = newest(answer if isinstance(answer, list) else [], option(conn, "update_test"))
            problem = "" if release else "nothing_published"
    except httpx.HTTPError:
        problem = "unreachable"
    except (ValueError, RecursionError):
        problem = "github"
    with db.transaction(conn):
        db.put_setting(conn, "update_checked_at", now)
        db.put_setting(conn, "update_problem", problem)
        if release or problem == "nothing_published":
            db.put_setting(conn, "update_newest", json.dumps({"version": release.version, "notes": release.notes}) if release else "")


def available(conn: sqlite3.Connection) -> Release | None:
    """A version newer than this one, as far as we know."""
    stored = db.setting(conn, "update_newest")
    release = Release(**json.loads(stored)) if stored else None
    return release if release and order(release.version) > order(VERSION) else None


def ask(config: Config, conn: sqlite3.Connection, now: int) -> None:
    """Knock on the helper's door. It answers through its state file."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as door:
            door.settimeout(5)
            door.connect(str(config.update_socket))
            door.sendall(b"test\n" if option(conn, "update_test") else b"stable\n")
    except OSError as exc:
        raise NoHelper from exc
    db.put_setting(conn, "update_asked_at", now)


def state(config: Config) -> dict:
    """What the helper says it is doing. It writes this file; we only read it."""
    try:
        with (config.update_dir / "state.json").open("rb") as file:
            found = json.loads(file.read(4096))
        if found["phase"] in PHASES:
            return {"phase": found["phase"], "from": str(found["from"]), "to": str(found["to"]), "started": int(found["started"]),
                    "at": int(found["at"]), "problem": str(found["problem"])}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"phase": "none", "from": "", "to": "", "started": 0, "at": 0, "problem": ""}


def notes_of(version: str) -> str:
    """What CHANGELOG.md says about a version."""
    packed, source = resources.files("app").joinpath("CHANGELOG.md"), Path(__file__).parent.parent / "CHANGELOG.md"
    file = packed if packed.is_file() else source
    text = file.read_text(encoding="utf-8") if file.is_file() else ""
    found = re.search(rf"^## \[{re.escape(version)}\].*?\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    return found[1].strip() if found else ""


def remember_start(conn: sqlite3.Connection) -> None:
    before = db.setting(conn, "version")
    if before != VERSION:
        db.put_setting(conn, "version", VERSION)
        if before:
            activity.note(conn, "", "updated", old=before, new=VERSION)


def every_hour(config: Config, conn: sqlite3.Connection, now: int, hour: int) -> None:
    """The daily look for a new version, and the nightly update if you turned it on."""
    if option(conn, "update_look") or option(conn, "update_auto"):
        checked = int(db.setting(conn, "update_checked_at", "0"))
        if now - checked >= DAY - 1800 or checked > now:
            look(conn, now)
    if option(conn, "update_auto") and hour == NIGHT:
        release = available(conn)
        if release and db.setting(conn, "update_tried") != release.version:  # a version that failed isn't tried every night
            db.put_setting(conn, "update_tried", release.version)
            try:
                ask(config, conn, now)
                activity.note(conn, "", "update_night", new=release.version)
            except NoHelper:
                pass
