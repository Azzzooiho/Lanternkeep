"""Turns what the database knows into what a page shows. No wording in here, only locale keys."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from app.checks import types
from app.engine.status import ORDER, Shown, shown, worst

SORTS = ("status", "name", "group")
RANK = {**{s: i for i, s in enumerate(ORDER)}, "paused": len(ORDER)}


@dataclass(frozen=True)
class CheckView:
    key: str
    type: str
    label: str
    affects: str
    every: int
    state: Shown
    target: str              # host:port, for the approval button
    has_link: bool


@dataclass(frozen=True)
class ProjectView:
    row: sqlite3.Row
    status: str
    checks: list[CheckView]

    @property
    def main(self) -> CheckView | None:
        """The check that explains the status."""
        return min(self.checks, key=lambda c: RANK[c.state.status], default=None)


def checks_of(conn: sqlite3.Connection, project: sqlite3.Row, now: int) -> list[CheckView]:
    found = []
    for r in conn.execute(
            "SELECT c.*, s.status, s.since, s.last_run, s.last_good, s.message, s.args, s.detail, s.streak, l.check_id AS link "
            "FROM checks c LEFT JOIN check_state s ON s.check_id = c.id LEFT JOIN push_links l ON l.check_id = c.id "
            "WHERE c.project_id = ? AND c.gone_at IS NULL ORDER BY c.position, c.id", (project["id"],)).fetchall():
        target = types()[r["type"]].target(json.loads(r["config"])) if r["type"] in types() else None
        found.append(CheckView(r["key"], r["type"], r["label"], r["affects"], r["every"], shown(r, now, r["every"]),
                               f"{target[0]}:{target[1]}" if target else "", r["link"] is not None))
    return found


def project_status(project: sqlite3.Row, checks: list[CheckView]) -> str:
    return "paused" if project["state"] != "active" else worst([c.state.status for c in checks])


def overview(conn: sqlite3.Connection, now: int, sort: str) -> list[ProjectView]:
    found = []
    for project in conn.execute("SELECT * FROM projects WHERE state != 'archived' ORDER BY name COLLATE NOCASE").fetchall():
        checks = checks_of(conn, project, now)
        found.append(ProjectView(project, project_status(project, checks), checks))
    if sort == "status":
        found.sort(key=lambda p: RANK[p.status])
    elif sort == "group":
        found.sort(key=lambda p: (not p.row["grp"], p.row["grp"].lower()))
    return found


def headline(found: list[ProjectView], watching: bool) -> tuple[str, str, dict]:
    """The one sentence on top: status, locale key and values."""
    if not watching:
        return "unknown", "home.not_watching", {}
    if not found:
        return "unknown", "home.empty", {}
    bad = [p for p in found if p.status in ("down", "degraded")]
    unsure = [p for p in found if p.status == "unknown"]
    if bad:
        return min((p.status for p in bad), key=ORDER.index), "home.trouble", {"n": len(bad), "name": bad[0].row["name"]}
    if unsure:
        return "unknown", "home.unsure", {"n": len(unsure), "name": unsure[0].row["name"]}
    if all(p.status == "paused" for p in found):
        return "paused", "home.paused", {}
    return "ok", "home.fine", {}


def recent_changes(conn: sqlite3.Connection, project_id: int) -> list[dict]:
    return [{**dict(r), "args": json.loads(r["args"])} for r in conn.execute(
        "SELECT h.*, c.label FROM status_changes h JOIN checks c ON c.id = h.check_id WHERE c.project_id = ? "
        "ORDER BY h.at DESC, h.id DESC LIMIT 15", (project_id,))]


def memory_mb() -> int | None:
    try:
        lines = Path("/proc/self/status").read_text().splitlines()
        return round(int(next(x for x in lines if x.startswith("VmRSS")).split()[1]) / 1024)
    except (OSError, StopIteration, ValueError):
        return None
