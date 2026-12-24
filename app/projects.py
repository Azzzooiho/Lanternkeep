"""Project files: the truth about what is watched. The browser and a text editor change the same files."""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
import sqlite3
import tempfile
import threading
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import tomlkit

from app import db, scene
from app.checks import types
from app.checks.base import BadSetting, Setting, duration, seconds
from app.engine import status

SLUG = re.compile(r"(?!new$)[a-z0-9][a-z0-9-]{0,39}")
STATES = ("active", "paused", "archived")
ALERTS = ("", "urgent", "minor", "off")
COLOUR = re.compile(r"#[0-9a-f]{6}")
MOST_BYTES, MOST_CHECKS = 64 * 1024, 50
FIELDS = (Setting("name", required=True), Setting("description"), Setting("link", "url"), Setting("group"))
lengths = {"name": 60, "group": 40, "label": 80}
editing = threading.Lock()  # one change to the files at a time


class FileProblem(ValueError):
    """What is wrong with a project file: a locale key, its values, and the line if it is known."""

    def __init__(self, key: str, line: int | None = None, **args):
        super().__init__(key)
        self.key, self.line, self.args_ = key, line, args

    def as_json(self) -> str:
        return json.dumps({"key": self.key, "line": self.line, "args": self.args_})


class Changed(Exception):
    """The file is no longer what the form was filled in from."""


@dataclass(frozen=True)
class CheckDef:
    key: str
    type: str
    label: str
    affects: str
    every: int
    config: dict


@dataclass(frozen=True)
class ProjectDef:
    slug: str
    name: str
    description: str
    link: str
    group: str
    state: str
    checks: list[CheckDef] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    alerts: str = ""
    building: str = ""
    colour: str = ""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def slugify(name: str, taken: set[str]) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:34].strip("-") or "project"
    slug, count = base, 1
    while slug in taken or slug == "new":  # "new" is the address of the form
        count += 1
        slug = f"{base}-{count}"
    return slug


def _line(text: str, name: str, block: int | None = None) -> int | None:
    """Where a setting is written, as good as can be told: `block` is the number of its [[checks]] part."""
    seen = -1
    for number, line in enumerate(text.splitlines(), 1):
        if re.match(r"\s*\[\[\s*checks\s*\]\]", line):
            seen += 1
            if seen == block and name == "":
                return number
        elif (block is None and seen < 0 or seen == block) and re.match(rf"\s*[\"']?{re.escape(name)}[\"']?\s*=", line) and name:
            return number
    return _line(text, "", block) if name and block is not None else None


def short(value: str, name: str) -> str:
    if len(value) > lengths.get(name, 300):
        raise BadSetting(name, "setting.long", n=lengths.get(name, 300))
    return value


def clean_check(given: dict, taken: set[str] = frozenset()) -> CheckDef:
    """One check from a file or a form, or BadSetting."""
    given = dict(given)
    kind = given.pop("type", None)
    check = types().get(kind) if isinstance(kind, str) else None
    if not check:
        raise BadSetting("type", "setting.type", name=str(kind)[:40])
    key = given.pop("id", None)
    if not isinstance(key, str) or not SLUG.fullmatch(key):
        raise BadSetting("id", "setting.id")
    if key in taken:
        raise BadSetting("id", "setting.twice", name=key)
    label = short(Setting("label").clean(given.pop("label", None)), "label") or key
    affects = short(Setting("affects").clean(given.pop("affects", None)), "affects")
    every = given.pop("every", None)
    if check.fixed_every:
        if every is not None:
            raise BadSetting("every", "setting.unknown", name="every")
        length = check.fixed_every
    else:
        length = seconds(Setting("every", "duration", check.every, low=20, high=check.longest).clean(every))
    return CheckDef(key, kind, label, affects, length, check.clean(given))


def clean_needs(given, slug: str) -> list[str]:
    if not isinstance(given, list) or len(given) > MOST_CHECKS or not all(isinstance(n, str) and SLUG.fullmatch(n) for n in given):
        raise BadSetting("depends_on", "setting.needs")
    if slug in given:
        raise BadSetting("depends_on", "setting.needs_itself")
    return list(dict.fromkeys(given))


def clean_look(building, colour) -> tuple[str, str]:
    """How the project looks in the drawing. Empty means: what the project suggests, or else automatic."""
    if building and building not in scene.KINDS:
        raise BadSetting("building", "setting.building", names=", ".join(scene.KINDS))
    if colour and not (isinstance(colour, str) and COLOUR.fullmatch(colour.lower())):
        raise BadSetting("colour", "setting.colour")
    return building or "", (colour or "").lower()


def clean_alerts(given) -> str:
    if given not in ALERTS:
        raise BadSetting("alerts", "setting.alerts")
    return given


def parse(slug: str, raw: bytes) -> ProjectDef:
    if len(raw) > MOST_BYTES:
        raise FileProblem("file.too_big")
    try:
        text = raw.decode("utf-8")
        data = tomllib.loads(text)
    except UnicodeDecodeError:
        raise FileProblem("file.not_text") from None
    except (tomllib.TOMLDecodeError, RecursionError) as exc:
        found = re.search(r"at line (\d+)", str(exc))
        raise FileProblem("file.not_toml", int(found[1]) if found else len(raw.splitlines()) or 1) from None

    def explain(exc: BadSetting, block: int | None = None) -> FileProblem:
        return FileProblem("file.setting", _line(text, exc.name, block), name=exc.name, problem=exc.key, args=exc.args_)

    checks = data.pop("checks", [])
    if not isinstance(checks, list) or not all(isinstance(c, dict) for c in checks) or len(checks) > MOST_CHECKS:
        raise FileProblem("file.checks", _line(text, "", 0), n=MOST_CHECKS)
    try:
        values = {f.name: short(f.clean(data.pop(f.name, None)), f.name) for f in FIELDS}
        state = data.pop("state", "active")
        if state not in STATES:
            raise BadSetting("state", "setting.state")
        needs = clean_needs(data.pop("depends_on", []), slug)
        alerts = clean_alerts(data.pop("alerts", ""))
        building, colour = clean_look(data.pop("building", ""), data.pop("colour", ""))
        for name in data:
            raise BadSetting(name, "setting.unknown", name=name)
    except BadSetting as exc:
        raise explain(exc) from None
    found: list[CheckDef] = []
    for block, given in enumerate(checks):
        try:
            found.append(clean_check(given, {c.key for c in found}))
        except BadSetting as exc:
            raise explain(exc, block) from None
    return ProjectDef(slug, state=state, checks=found, needs=needs, alerts=alerts, building=building, colour=colour, **values)


# --- files to database ------------------------------------------------------------------------------


def read_folder(folder: Path) -> dict[str, bytes]:
    found = {}
    if folder.is_dir():
        for path in sorted(folder.glob("*.toml")):
            if SLUG.fullmatch(path.stem) and path.is_file():
                try:
                    with path.open("rb") as file:
                        found[path.stem] = file.read(MOST_BYTES + 1)
                except OSError:
                    found[path.stem] = b"\0"  # there, but unreadable: say so instead of archiving it
    return found


def misnamed(folder: Path) -> list[str]:
    """Files that look like project files but can't be used because of their name."""
    return sorted(p.name[:60] for p in folder.glob("*.toml") if not SLUG.fullmatch(p.stem)) if folder.is_dir() else []


def sync(conn: sqlite3.Connection, folder: Path, now: int) -> bool:
    """Bring the database in line with the files. Returns whether anything changed."""
    changed = False
    with db.transaction(conn):
        # Read inside the transaction, so an older look at the files can never overwrite a newer one.
        files = read_folder(folder)
        known = {p["slug"]: p for p in conn.execute("SELECT * FROM projects")}
        for slug, raw in files.items():
            old = known.get(slug)
            if old and old["file_hash"] == digest(raw):
                continue
            changed = True
            try:
                wanted = parse(slug, raw)
            except FileProblem as exc:
                if old:  # keep the last good version running
                    conn.execute("UPDATE projects SET file_hash = ?, problem = ? WHERE id = ?", (digest(raw), exc.as_json(), old["id"]))
                else:
                    conn.execute("INSERT INTO projects (slug, name, state, file_hash, problem, added_at) VALUES (?, ?, 'active', ?, ?, ?)",
                                 (slug, slug, digest(raw), exc.as_json(), now))
                continue
            _store(conn, wanted, digest(raw), now)
        for slug, old in known.items():
            if slug not in files and old["file_hash"]:
                changed = True
                conn.execute("UPDATE projects SET state = 'archived', file_hash = '', problem = '' WHERE id = ?", (old["id"],))
                _stop_checks(conn, old["id"], now)
        if changed:
            _settle(conn)
    return changed


def _settle(conn: sqlite3.Connection) -> None:
    """Give every project a fixed place in the drawing. An archived one leaves, and the next newcomer takes the free place."""
    conn.execute("UPDATE projects SET place = NULL WHERE state = 'archived'")
    taken = {r[0] for r in conn.execute("SELECT place FROM projects WHERE place IS NOT NULL")}
    free = (n for n in itertools.count() if n not in taken)
    for row in conn.execute("SELECT id FROM projects WHERE place IS NULL AND state != 'archived' ORDER BY id").fetchall():
        conn.execute("UPDATE projects SET place = ? WHERE id = ?", (next(free), row["id"]))


def _stop_checks(conn: sqlite3.Connection, project_id: int, now: int) -> None:
    for check in conn.execute("SELECT id FROM checks WHERE project_id = ?", (project_id,)).fetchall():
        status.forget(conn, check["id"], now, "paused")


def _store(conn: sqlite3.Connection, wanted: ProjectDef, file_hash: str, now: int) -> None:
    old = conn.execute("SELECT state FROM projects WHERE slug = ?", (wanted.slug,)).fetchone()
    conn.execute(
        "INSERT INTO projects (slug, name, description, link, grp, state, alerts, building, colour, file_hash, added_at, position) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, (SELECT coalesce(max(position), 0) + 1 FROM projects)) "
        "ON CONFLICT (slug) DO UPDATE SET name = excluded.name, description = excluded.description, link = excluded.link, "
        "grp = excluded.grp, state = excluded.state, alerts = excluded.alerts, building = excluded.building, colour = excluded.colour, file_hash = excluded.file_hash, problem = ''",
        (wanted.slug, wanted.name, wanted.description, wanted.link, wanted.group, wanted.state, wanted.alerts, wanted.building, wanted.colour, file_hash, now))
    project_id = conn.execute("SELECT id FROM projects WHERE slug = ?", (wanted.slug,)).fetchone()[0]
    conn.execute("DELETE FROM dependencies WHERE project_id = ?", (project_id,))
    conn.executemany("INSERT INTO dependencies VALUES (?, ?)", [(project_id, n) for n in wanted.needs])
    for position, check in enumerate(wanted.checks):
        before = conn.execute("SELECT * FROM checks WHERE project_id = ? AND key = ?", (project_id, check.key)).fetchone()
        config = json.dumps(check.config, sort_keys=True)
        conn.execute(
            "INSERT INTO checks (project_id, key, type, label, affects, every, config, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (project_id, key) DO UPDATE SET type = excluded.type, label = excluded.label, affects = excluded.affects, "
            "every = excluded.every, config = excluded.config, position = excluded.position, gone_at = NULL",
            (project_id, check.key, check.type, check.label, check.affects, check.every, config, position))
        if before and (before["type"] != check.type or before["config"] != config or before["gone_at"]):
            status.forget(conn, before["id"], now, "unknown")
            for child in conn.execute("SELECT id FROM checks WHERE parent_id = ? AND gone_at IS NULL", (before["id"],)).fetchall():
                status.forget(conn, child["id"], now, "unknown")
    keys = [c.key for c in wanted.checks]
    for gone in conn.execute("SELECT id, key FROM checks WHERE project_id = ? AND gone_at IS NULL", (project_id,)).fetchall():
        if gone["key"].split("/")[0] not in keys:  # what a project reported goes with the check that asked for it
            conn.execute("UPDATE checks SET gone_at = ? WHERE id = ?", (now, gone["id"]))
            status.forget(conn, gone["id"], now, "paused")
    if old and old["state"] != wanted.state:
        if wanted.state == "active":
            for check in conn.execute("SELECT id FROM checks WHERE project_id = ? AND gone_at IS NULL", (project_id,)).fetchall():
                status.forget(conn, check["id"], now, "unknown")
        else:
            _stop_checks(conn, project_id, now)


# --- browser to files -------------------------------------------------------------------------------


def write(folder: Path, slug: str, raw: bytes) -> None:
    """Swap the file in one step, so a crash leaves the old or the new one, never half of it."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".new-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, folder / f"{slug}.toml")
    except BaseException:
        os.unlink(temporary)
        raise


def read(folder: Path, slug: str) -> bytes:
    if not SLUG.fullmatch(slug):
        raise FileNotFoundError(slug)
    return (folder / f"{slug}.toml").read_bytes()


def _item(check: CheckDef) -> dict:
    """What to write down: only settings that differ from the usual."""
    kind = types()[check.type]
    item = {"id": check.key, "type": check.type, "label": check.label}
    if check.affects:
        item["affects"] = check.affects
    if not kind.fixed_every:
        item["every"] = duration(check.every)
    item.update({s.name: check.config[s.name] for s in kind.settings
                 if s.required or not s.advanced and check.config[s.name] != "" or check.config[s.name] != s.default})
    return item


def create(folder: Path, name: str, values: dict, check: CheckDef | None, taken: set[str]) -> str:
    with editing:
        slug = slugify(name, taken | set(read_folder(folder)))
        doc = tomlkit.document()
        for key, value in {"name": name, **values}.items():
            if value:
                doc[key] = value
        if check:
            blocks = tomlkit.aot()
            blocks.append(tomlkit.item(_item(check)))
            doc["checks"] = blocks
        raw = tomlkit.dumps(doc).encode()
        parse(slug, raw)
        write(folder, slug, raw)
        return slug


def rebuild(conn: sqlite3.Connection, folder: Path, slug: str) -> None:
    """Write the file of an archived project again after someone deleted it."""
    project = conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
    doc = tomlkit.document()
    for key, value in (("name", project["name"]), ("description", project["description"]), ("link", project["link"]),
                       ("group", project["grp"]), ("alerts", project["alerts"]), ("building", project["building"]), ("colour", project["colour"])):
        if value:
            doc[key] = value
    blocks = tomlkit.aot()
    for c in conn.execute("SELECT * FROM checks WHERE project_id = ? AND gone_at IS NULL AND parent_id IS NULL ORDER BY position", (project["id"],)):
        blocks.append(tomlkit.item(_item(CheckDef(c["key"], c["type"], c["label"], c["affects"], c["every"], json.loads(c["config"])))))
    needs = [r[0] for r in conn.execute("SELECT needs FROM dependencies WHERE project_id = ?", (project["id"],))]
    if needs:
        doc["depends_on"] = needs
    if len(blocks):
        doc["checks"] = blocks
    raw = tomlkit.dumps(doc).encode()
    parse(slug, raw)
    with editing:
        if not (folder / f"{slug}.toml").exists():
            write(folder, slug, raw)


def edit(folder: Path, slug: str, seen: str, change) -> bytes:
    """Change a file but keep its comments and order. `seen` is the hash of the version the change was based on."""
    with editing:
        raw = read(folder, slug)
        parse(slug, raw)  # a file with a mistake has to be repaired by hand first
        if seen and digest(raw) != seen:
            raise Changed
        doc = tomlkit.parse(raw.decode("utf-8"))
        change(doc)
        new = tomlkit.dumps(doc).encode()
        parse(slug, new)
        write(folder, slug, new)
        return raw


def go_back(folder: Path, slug: str, before: bytes) -> bytes:
    """Put an earlier version of a file back. Returns what it said until now."""
    with editing:
        raw = read(folder, slug)
        parse(slug, before)
        write(folder, slug, before)
        return raw


def would_circle(conn: sqlite3.Connection, slug: str, needs: list[str]) -> str:
    """The project that already depends on this one, if `needs` would close a circle."""
    links: dict[str, list[str]] = {}
    for r in conn.execute("SELECT p.slug, d.needs FROM dependencies d JOIN projects p ON p.id = d.project_id"):
        links.setdefault(r["slug"], []).append(r["needs"])
    for start in needs:
        todo, seen = [start], set()
        while todo:
            at = todo.pop()
            if at == slug:
                return start
            if at not in seen:
                seen.add(at)
                todo += links.get(at, [])
    return ""


def set_values(values: dict):
    def change(doc):
        for key, value in values.items():
            if value:
                doc[key] = value
            elif key in doc:
                del doc[key]
    return change


def put_check(check: CheckDef):
    def change(doc):
        item = _item(check)
        for block in doc.get("checks", []):
            if block.get("id") == check.key:
                for name in [n for n in block if n not in item]:
                    del block[name]
                for name, value in item.items():
                    if block.get(name) != value:
                        block[name] = value
                return
        if "checks" not in doc:
            doc["checks"] = tomlkit.aot()
        doc["checks"].append(tomlkit.item(item))
    return change


def drop_check(key: str):
    def change(doc):
        blocks = doc.get("checks", [])
        for index, block in enumerate(blocks):
            if block.get("id") == key:
                del blocks[index]
                break
        if "checks" in doc and not len(blocks):
            del doc["checks"]
    return change


# --- addresses --------------------------------------------------------------------------------------


def approve(conn: sqlite3.Connection, project_id: int, now: int, key: str) -> None:
    """The owner agrees that this check contacts its address."""
    row = conn.execute("SELECT type, config FROM checks WHERE project_id = ? AND key = ?", (project_id, key)).fetchone()
    targets = types()[row["type"]].targets(json.loads(row["config"])) if row else []
    for target in targets:
        conn.execute("INSERT OR IGNORE INTO approved_addresses VALUES (?, ?, ?, ?)", (project_id, *target, now))


def is_approved(conn: sqlite3.Connection, project_id: int, target: tuple[str, int] | None) -> bool:
    return target is None or conn.execute(
        "SELECT 1 FROM approved_addresses WHERE project_id = ? AND host = ? AND port = ?", (project_id, *target)).fetchone() is not None
