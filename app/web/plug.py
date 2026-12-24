"""Plugging in projects: smart adding, the contract tester, their order, earlier versions and quick search."""
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app import activity, contract, projects, tokens
from app import db as database
from app.checks import contract as status_page
from app.checks.base import BadSetting, Setting
from app.vault import Unreadable
from app.web import text, view


def remember(conn: sqlite3.Connection, slug: str, who: str, before: bytes) -> None:
    conn.execute("INSERT INTO file_history (slug, at, who, before) VALUES (?, ?, ?, ?)", (slug, int(time.time()), who, before))


def versions(conn: sqlite3.Connection, slug: str) -> list[dict]:
    return [{"id": r["id"], "at": r["at"], "who": r["who"], "text": bytes(r["before"]).decode("utf-8", "replace")}
            for r in conn.execute("SELECT * FROM file_history WHERE slug = ? ORDER BY id DESC LIMIT 10", (slug,))]


def tidy_address(typed: str) -> str:
    typed = typed.strip()
    return typed if "://" in typed or not typed else f"http://{typed}"


def routes(app: FastAPI, c: SimpleNamespace) -> None:
    config, vault, page, Db, User = c.config, c.vault, c.page, c.Db, c.User

    def in_words(problems: list[contract.Problem]) -> list[str]:
        return [text.t(f"contract.bad.{p.key}", **p.as_args()) for p in problems]

    def read_address(form) -> tuple[str, str]:
        url, token = Setting("url", "url", required=True).clean(tidy_address(form.get("url", ""))), tokens.clean(form.get("token", ""))
        if token is None:
            raise BadSetting("token", "setting.token")
        return url, token

    # --- a project that describes itself ------------------------------------------------------

    @app.post("/projects/new/look")
    async def smart_look(request: Request, user: User):
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        try:
            url, token = read_address(form)
        except BadSetting as exc:
            problem, wrong = c.say_problem(exc)
            return page(request, "smart.html", 400, user=user, here="home", form=form, problem=problem, wrong=wrong)
        # Typing an address and pressing the button is the owner's approval to contact it, this once.
        loose = form.get("any_certificate") == "on"
        result, problems = await status_page.look(url, token, int(time.time()), any_certificate=loose)
        if not result.report:
            return page(request, "smart.html", 422, user=user, here="home", form={**form, "url": url}, result=result, problems=in_words(problems))
        sealed = vault.seal(json.dumps([url, token, loose]), f"smart:{user['id']}")
        return page(request, "preview.html", user=user, here="home", result=result, report=result.report, warnings=in_words(problems),
                    url=url, sealed=sealed, form={"name": result.report.name}, page_at=status_page.page_of(url))

    @app.post("/projects/new/smart")
    def smart_add(request: Request, conn: Db, user: User, sealed: Annotated[str, Form()], contract_id: Annotated[str, Form()] = "",
                  name: Annotated[str, Form()] = "", group: Annotated[str, Form()] = ""):
        try:
            url, token, loose = json.loads(vault.open(sealed, f"smart:{user['id']}"))
            name = projects.short(Setting("name", required=True).clean(name.strip()), "name")
            group = projects.short(Setting("group").clean(group), "group")
            check = projects.clean_check({"id": "status-page", "type": "contract", "label": text.t("check.contract.name"), "url": url,
                                          "expect_id": contract_id[:64], "any_certificate": loose})
        except (Unreadable, BadSetting) as exc:
            problem, wrong = c.say_problem(exc) if isinstance(exc, BadSetting) else (text.t("smart.start_over"), "")
            return page(request, "smart.html", 400, user=user, here="home", form={}, problem=problem, wrong=wrong)
        taken = {r[0] for r in conn.execute("SELECT slug FROM projects")}
        slug = projects.create(config.project_dir, name, {"group": group}, check, taken)
        c.apply_files(conn, slug, check.key)
        c.keep_token(conn, c.the_project(conn, slug)["id"], check, token)
        activity.note(conn, user["name"], "project_add", c.address(request), name=name)
        return RedirectResponse(f"/projects/{slug}", 303)

    # --- tester -------------------------------------------------------------------------------

    @app.get("/tester")
    def tester(request: Request, user: User):
        return page(request, "tester.html", user=user, here="settings", form={}, way="address")

    @app.post("/tester")
    async def test(request: Request, user: User):
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        way, now, more = "text" if form.get("way") == "text" else "address", int(time.time()), {}
        try:
            if way == "text":
                result, problems = status_page.judge(form.get("reply", "").encode("utf-8", "replace"), now)
            else:
                url, token = read_address(form)
                form["url"], more["page_at"] = url, status_page.page_of(url)
                result, problems = await status_page.look(url, token, now, any_certificate=form.get("any_certificate") == "on")
        except BadSetting as exc:
            more["problem"], more["wrong"] = c.say_problem(exc)
            return page(request, "tester.html", 400, user=user, here="settings", form=form, way=way, **more)
        return page(request, "tester.html", user=user, here="settings", form=form, way=way, result=result, report=result.report,
                    problems=in_words(problems), **more)

    @app.get("/contract/v1.schema.json")
    def schema(user: User):
        return Response((contract_folder / "v1.schema.json").read_bytes(), media_type="application/schema+json")

    contract_folder = Path(contract.__file__).parent

    # --- order --------------------------------------------------------------------------------

    @app.get("/arrange")
    def arrange(request: Request, conn: Db, user: User):
        found, groups = view.overview(conn, int(time.time()), "own"), []
        for p in found:
            if not groups or groups[-1][0] != p.row["grp"]:
                groups.append((p.row["grp"], []))
            groups[-1][1].append(p)
        return page(request, "arrange.html", user=user, here="home", groups=groups)

    @app.post("/arrange")
    def move(conn: Db, user: User, move: Annotated[str, Form()], what: Annotated[str, Form()] = "", group: Annotated[str, Form()] = ""):
        """Move a project within its group, or a whole group, one place."""
        step = {"up": -1, "down": 1}.get(move)
        if not step:
            raise HTTPException(404)
        with database.transaction(conn):
            blocks: list[tuple[str, list[str]]] = []
            for p in view.overview(conn, int(time.time()), "own"):
                if not blocks or blocks[-1][0] != p.row["grp"]:
                    blocks.append((p.row["grp"], []))
                blocks[-1][1].append(p.row["slug"])
            row = blocks if what == "" else next((b[1] for b in blocks if what in b[1]), [])
            at = next((i for i, b in enumerate(blocks) if b[0] == group), -1) if what == "" else row.index(what) if what in row else -1
            # Projects without a group always come last, so that block doesn't move.
            fixed = what == "" and (not group or 0 <= at + step < len(blocks) and not blocks[at + step][0])
            if at >= 0 and 0 <= at + step < len(row) and not fixed:
                row[at], row[at + step] = row[at + step], row[at]
                conn.executemany("UPDATE projects SET position = ? WHERE slug = ?",
                                 [(i, slug) for i, slug in enumerate((s for b in blocks for s in b[1]), 1)])
        return RedirectResponse(f"/arrange#{'p-' + what if what else 'top'}", 303)

    # --- earlier versions of a project's settings ----------------------------------------------

    @app.post("/projects/{slug}/versions/{version}")
    def go_back(request: Request, conn: Db, user: User, slug: str, version: int):
        project = c.the_project(conn, slug)
        row = conn.execute("SELECT before FROM file_history WHERE id = ? AND slug = ?", (version, slug)).fetchone()
        if not row:
            raise HTTPException(404)
        try:
            before = projects.go_back(config.project_dir, slug, bytes(row["before"]))
        except (projects.FileProblem, FileNotFoundError):
            return page(request, "message.html", 409, user=user, title=text.t("versions.failed"), body=text.t("versions.failed_body"), back=f"/projects/{slug}")
        remember(conn, slug, user["name"], before)
        c.apply_files(conn, slug)
        activity.note(conn, user["name"], "project_back", c.address(request), name=project["name"])
        return RedirectResponse(f"/projects/{slug}", 303)

    # --- quick search -------------------------------------------------------------------------

    @app.get("/search.json")
    def search(conn: Db, user: User):
        found = [{"name": text.t(key), "about": "", "url": url} for key, url in (
            ("nav.home", "/"), ("wall.title", "/wall"), ("project.add", "/projects/new"), ("arrange.title", "/arrange"), ("nav.incidents", "/incidents"), ("nav.homelab", "/homelab"), ("proxmox.connect", "/homelab/proxmox"), ("nav.settings", "/settings"), ("alerts.title", "/settings/alerts"), ("outside.title", "/settings/outside"), ("tester.title", "/tester"),
            ("archive.title", "/archive"), ("two.title", "/settings/two-step"), ("activity.title", "/settings/activity"), ("nav.about", "/about"))]
        for p in conn.execute("SELECT * FROM projects ORDER BY state = 'archived', name COLLATE NOCASE").fetchall():
            url = f"/projects/{p['slug']}"
            found.append({"name": p["name"], "about": text.t("archive.title") if p["state"] == "archived" else p["grp"], "url": url})
            found += [{"name": r["label"], "about": p["name"], "url": f"{url}#c-{r['key']}"} for r in conn.execute(
                "SELECT key, label FROM checks WHERE project_id = ? AND gone_at IS NULL ORDER BY position", (p["id"],))]
        return JSONResponse(found)
