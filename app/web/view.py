"""Turns what the database knows into what a page shows. No wording in here, only locale keys."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from app.checks import types
from app.checks.base import shown_target
from app.engine import incidents
from app.engine.status import ORDER, Shown, shown, worst

SORTS = ("status", "name", "group", "own")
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
    takes_token: bool = False
    has_token: bool = False
    level: str = ""
    report: dict | None = None                                   # version, summary and links, if it describes itself
    metrics: list[sqlite3.Row] = field(default_factory=list)
    has_charts: bool = False
    parts: list[CheckView] = field(default_factory=list)         # what the project itself reported


@dataclass(frozen=True)
class ProjectView:
    row: sqlite3.Row
    status: str
    checks: list[CheckView]  # with what projects reported, all in one row

    @property
    def main(self) -> CheckView | None:
        """The check that explains the status. What the project says about a part tells more than its headline."""
        return min(self.checks, key=lambda c: (RANK[c.state.status], c.type != "reported"), default=None)

    @property
    def link(self) -> str:
        return self.row["link"] or next((c.report["links"][0][1] for c in self.checks if c.report and c.report["links"]), "")

    @property
    def look(self) -> tuple[str, str]:
        """The building and colour that were chosen: by the owner, or else by the project itself."""
        said = next(((c.report["building"], c.report["colour"]) for c in self.checks if c.report), ("", ""))
        return self.row["building"] or said[0], self.row["colour"] or said[1]


def checks_of(conn: sqlite3.Connection, project: sqlite3.Row, now: int) -> list[CheckView]:
    """The checks of a project, with what it reported about itself below the check that asked."""
    found, by_id = [], {}
    for r in conn.execute(
            "SELECT c.*, s.status, s.since, s.last_run, s.last_good, s.message, s.args, s.detail, s.streak, l.check_id AS link, t.check_id AS token, "
            "(SELECT min(id) FROM series WHERE check_id = c.id) AS charts "
            "FROM checks c LEFT JOIN check_state s ON s.check_id = c.id LEFT JOIN push_links l ON l.check_id = c.id "
            "LEFT JOIN tokens t ON t.check_id = c.id "
            "WHERE c.project_id = ? AND c.gone_at IS NULL ORDER BY c.parent_id IS NOT NULL, c.position, c.id", (project["id"],)).fetchall():
        kind, config = types().get(r["type"]), json.loads(r["config"])
        one = CheckView(r["key"], r["type"], r["label"], r["affects"], r["every"], shown(r, now, r["every"]),
                        shown_target(kind.targets(config)) if kind else "", r["link"] is not None, bool(kind and kind.takes_token), r["token"] is not None,
                        config.get("level") or "", has_charts=r["charts"] is not None)
        by_id[r["id"]] = one
        if r["parent_id"] is None:
            found.append(one)
        elif r["parent_id"] in by_id:
            by_id[r["parent_id"]].parts.append(one)
    for r in conn.execute("SELECT r.* FROM reports r JOIN checks c ON c.id = r.check_id WHERE c.project_id = ?", (project["id"],)):
        if r["check_id"] in by_id:
            object.__setattr__(by_id[r["check_id"]], "report", {**dict(r), "links": json.loads(r["links"])})
    for r in conn.execute("SELECT m.* FROM metrics m JOIN checks c ON c.id = m.check_id WHERE c.project_id = ? ORDER BY m.position", (project["id"],)):
        if r["check_id"] in by_id:
            by_id[r["check_id"]].metrics.append(r)
    return found


def flat(checks: list[CheckView]) -> list[CheckView]:
    return [one for c in checks for one in (*c.parts, c)]


def project_status(project: sqlite3.Row, checks: list[CheckView]) -> str:
    return "paused" if project["state"] != "active" else worst([c.state.status for c in flat(checks)])


def needs_of(conn: sqlite3.Connection, project: sqlite3.Row, now: int) -> tuple[list[dict], list[dict]]:
    """What this project depends on, and what depends on it, with their status."""
    def seen(slug: str) -> dict:
        row = conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
        if not row or row["state"] == "archived":
            return {"slug": slug, "name": row["name"] if row else slug, "status": "", "there": row is not None}
        return {"slug": slug, "name": row["name"], "status": project_status(row, checks_of(conn, row, now)), "there": True}
    needs = [seen(r[0]) for r in conn.execute("SELECT needs FROM dependencies WHERE project_id = ? ORDER BY needs", (project["id"],)).fetchall()]
    needed = [seen(r[0]) for r in conn.execute(
        "SELECT p.slug FROM dependencies d JOIN projects p ON p.id = d.project_id WHERE d.needs = ? AND p.state != 'archived' ORDER BY p.slug",
        (project["slug"],)).fetchall()]
    return needs, needed


def came_and_went(conn: sqlite3.Connection, project_id: int, now: int) -> list[sqlite3.Row]:
    """Checks and numbers that the project itself added or removed this week."""
    return conn.execute("SELECT * FROM project_changes WHERE project_id = ? AND at > ? ORDER BY id DESC LIMIT 10", (project_id, now - 7 * 86400)).fetchall()


def overview(conn: sqlite3.Connection, now: int, sort: str) -> list[ProjectView]:
    found = []
    for project in conn.execute("SELECT * FROM projects WHERE state != 'archived' ORDER BY name COLLATE NOCASE").fetchall():
        checks = checks_of(conn, project, now)
        found.append(ProjectView(project, project_status(project, checks), flat(checks)))
    if sort == "status":
        found.sort(key=lambda p: RANK[p.status])
    elif sort == "own":
        first: dict[str, int] = {}
        for p in found:
            first[p.row["grp"]] = min(first.get(p.row["grp"], p.row["position"]), p.row["position"])
        found.sort(key=lambda p: (not p.row["grp"], first[p.row["grp"]], p.row["grp"].lower(), p.row["position"]))
    elif sort == "group":
        found.sort(key=lambda p: (not p.row["grp"], p.row["grp"].lower()))
    return found


def causes(conn: sqlite3.Connection) -> dict[int, str]:
    """For projects that are probably only in trouble because of another one: its name."""
    return {r["project_id"]: r["name"] for r in conn.execute(
        "SELECT DISTINCT c.project_id, i.name FROM incident_checks m JOIN incidents i ON i.id = m.incident_id JOIN checks c ON c.id = m.check_id "
        "WHERE i.ended_at IS NULL AND m.recovered_at IS NULL AND c.project_id != i.project_id")}


def calm(conn: sqlite3.Connection, now: int) -> dict[int, int]:
    """Projects in maintenance, also through something they need, and until when."""
    inside = incidents.in_maintenance(conn, now)
    if not inside:
        return {}
    own = dict(conn.execute("SELECT project_id, max(ends_at) FROM maintenance WHERE started_at <= ? AND ends_at > ? GROUP BY project_id", (now, now)).fetchall())
    above = incidents.needs(conn)
    return {p: max(own[x] for x in (None, p, *above.get(p, ())) if x in own) for p in inside}


def headline(found: list[ProjectView], watching: bool, causes: dict[int, str], calm: set[int]) -> tuple[str, str, dict]:
    """The one sentence on top: status, locale key and values."""
    if not watching:
        return "unknown", "home.not_watching", {}
    if not found:
        return "unknown", "home.empty", {}
    bad = [p for p in found if p.status in ("down", "degraded")]
    unsure = [p for p in found if p.status == "unknown"]
    bad, quiet = [p for p in bad if p.row["id"] not in calm], [p for p in bad if p.row["id"] in calm]
    unsure = [p for p in unsure if p.row["id"] not in calm]
    if bad:
        roots = [p for p in bad if p.row["id"] not in causes]
        level = min((p.status for p in bad), key=ORDER.index)
        if len(roots) < len(bad) and len({causes.get(p.row["id"], p.row["name"]) for p in bad}) == 1:
            return level, "home.cause", {"n": len(bad) - len(roots), "name": next(causes[p.row["id"]] for p in bad if p.row["id"] in causes)}
        return min((p.status for p in bad), key=ORDER.index), "home.trouble", {"n": len(bad), "name": bad[0].row["name"]}
    if unsure:
        return "unknown", "home.unsure", {"n": len(unsure), "name": unsure[0].row["name"]}
    if quiet:
        return "paused", "home.calm", {"n": len(quiet), "name": quiet[0].row["name"]}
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
