"""The web app: wiring, security checks and pages."""
import json
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from app import activity, backup, contract, projects, scene, tokens, updates
from app import db as database
from app.checks import types
from app.checks.base import STATUSES, BadSetting, CheckType, Setting, shown_target
from app.engine import reports
from app.config import PRODUCT_NAME, VERSION, Config
from app.engine.checker import Checker
from app.vault import Vault
from app.web import about, account, auth, homelab, plug, text, trouble, view, village
from app.web.story import advice, story

HERE = Path(__file__).parent
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
# Cookies are shared by every app on the same machine, whatever its port, so these names must be our own.
LOOK = "tower_look"
COLOURS = {"red": "#b8452f", "orange": "#c97b2a", "yellow": "#c2a52c", "green": "#4e9a4a", "teal": "#2f9489", "blue": "#3d74b8", "purple": "#7a52b3", "pink": "#b84d8c", "grey": "#808a8c"}
MOST_FORM = 64 * 1024


class NeedsLogin(Exception):
    pass


def create_app(config: Config) -> FastAPI:
    config.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    config.project_dir.mkdir(exist_ok=True, mode=0o700)

    def open_db() -> sqlite3.Connection:
        return database.connect(config.db_path)

    first = open_db()
    try:
        database.migrate(first, lambda: backup.save(config, "before-update"))
        updates.remember_start(first)
        if not first.execute("SELECT 1 FROM users").fetchone():
            auth.setup_code(config.setup_code_path)
    finally:
        first.close()
    vault = Vault(config.key_path)

    def chores() -> None:
        conn, now = open_db(), int(time.time())
        try:
            activity.tidy(conn, now)
            updates.every_hour(config, conn, now, time.localtime(now).tm_hour)
        finally:
            conn.close()

    checker = Checker(open_db, config.project_dir, chores=chores, vault=vault)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if config.run_checker:
            checker.start()
        yield
        checker.stop()

    app = FastAPI(
        title=PRODUCT_NAME, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan,
        # Never send usage data anywhere, whatever the machine's environment says.
        telemetry={"auto_configure": False, "tracing": False, "metrics": False, "logs": False, "operation_spans": False})
    app.state.checker, app.state.open_db = checker, open_db
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(t=text.t, has=text.has, say=text.say, ago=text.ago, outline=text.outline, exact=text.exact, every=text.every, amount=text.amount,
                                 app_name=PRODUCT_NAME, version=VERSION)

    # --- security -----------------------------------------------------------------------------

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Also refuse visitors from outside that a proxy or tunnel lets in. There is no setting to turn this off.
        passed_on = [a.strip() for name in ("x-forwarded-for", "x-real-ip", "cf-connecting-ip") for a in request.headers.get(name, "").split(",")]
        if not all(auth.is_local_address(a) for a in [address_of(request), *filter(None, passed_on)]):
            return PlainTextResponse(text.t("error.not_local"), 403)
        # Scripts call their private link without a browser, so only that address skips the same-site rule.
        if request.method not in ("GET", "HEAD") and not request.url.path.startswith("/push/"):
            if not _same_site(request):
                return PlainTextResponse(text.t("error.cross_site"), 403)
            if not request.headers.get("content-length", "0").isdigit() or int(request.headers.get("content-length", "0")) > MOST_FORM \
                    or "transfer-encoding" in request.headers:
                return PlainTextResponse(text.t("error.too_big"), 413)
        reply = await call_next(request)
        reply.headers["Content-Security-Policy"] = CSP
        reply.headers["X-Content-Type-Options"] = "nosniff"
        # Not "no-referrer": browsers then send "Origin: null" and our own forms get refused.
        reply.headers["Referrer-Policy"] = "same-origin"
        if not request.url.path.startswith("/static/"):
            reply.headers["Cache-Control"] = "no-store"
        return reply

    def address_of(request: Request) -> str:
        return request.client.host if request.client else ""

    def _same_site(request: Request) -> bool:
        origin = request.headers.get("origin")
        if origin:
            return urlsplit(origin).netloc == request.headers.get("host")
        return request.headers.get("sec-fetch-site") == "same-origin"

    def get_db():
        conn = open_db()
        try:
            yield conn
        finally:
            conn.close()

    Db = Annotated[sqlite3.Connection, Depends(get_db)]

    def get_user(request: Request, conn: Db) -> sqlite3.Row:
        user = auth.user_for(conn, request.cookies.get(auth.COOKIE), int(time.time()))
        if not user:
            raise NeedsLogin
        return user

    User = Annotated[sqlite3.Row, Depends(get_user)]

    @app.exception_handler(NeedsLogin)
    async def to_login(request: Request, _: NeedsLogin):
        if request.headers.get("hx-request"):
            return PlainTextResponse("", 401, headers={"HX-Redirect": "/login"})
        return RedirectResponse("/login", 303)

    @app.exception_handler(404)
    async def not_found(request: Request, _):
        return page(request, "message.html", 404, title=text.t("error.404.title"), body=text.t("error.404.body"))

    @app.exception_handler(RequestValidationError)
    async def bad_form(request: Request, _):
        return page(request, "message.html", 422, title=text.t("error.form.title"), body=text.t("error.form.body"))

    @app.exception_handler(500)
    async def broken(request: Request, exc: Exception):
        # Only the kind of error: its text could hold private data.
        return page(request, "message.html", 500, title=text.t("error.500.title"), body=text.t("error.500.body"),
                    detail=type(exc).__name__)

    def page(request: Request, template: str, status: int = 200, /, **context) -> HTMLResponse:
        look = request.cookies.get(LOOK)
        if context.get("user"):
            conn = open_db()
            try:
                context["newer"] = updates.available(conn) is not None
            finally:
                conn.close()
        return templates.TemplateResponse(
            request, template, {"look": look if look in ("light", "dark") else "", **context}, status_code=status)

    @app.get("/alive")
    def alive(conn: Db):
        conn.execute("SELECT 1 FROM users").fetchone()
        if config.run_checker and not checker.alive:
            return PlainTextResponse("the checker stopped", 503)
        return PlainTextResponse("ok")

    # --- home ---------------------------------------------------------------------------------

    def watching() -> bool:
        return checker.alive or not config.run_checker

    def home_page(request, conn, user, template: str, sort: str):
        now = int(time.time())
        sort = sort if sort in view.SORTS else "status"
        found = view.overview(conn, now, sort)
        causes, calm = view.causes(conn), view.calm(conn, now)
        all_ = village.houses(found)
        mark, where = village.mark(all_), "wall" if template.startswith(("wall", "_wall")) else "home"
        return page(request, template, user=user, here="home", projects=found, sort=sort, sorts=view.SORTS, now=now, mark=mark,
                    picture=village.picture(all_, where) if request.query_params.get("scene") != mark else "", story=story, advice=advice,
                    headline=view.headline(found, watching(), causes, set(calm)), causes=causes, calm=calm,
                    hints=trouble.hints(conn, vault, now) if found else [], misnamed=projects.misnamed(config.project_dir))

    @app.get("/")
    def home(request: Request, conn: Db, user: User, sort: str = "status"):
        return home_page(request, conn, user, "home.html", sort)

    @app.get("/list")
    def home_list(request: Request, conn: Db, user: User, sort: str = "status"):
        return home_page(request, conn, user, "_live.html", sort)

    @app.get("/wall")
    def wall(request: Request, conn: Db, user: User):
        return home_page(request, conn, user, "wall.html", "status")

    @app.get("/wall/live")
    def wall_live(request: Request, conn: Db, user: User):
        return home_page(request, conn, user, "_wall.html", "status")

    # --- projects -----------------------------------------------------------------------------

    def the_project(conn, slug: str) -> sqlite3.Row:
        found = conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
        if not found:
            raise HTTPException(404)
        return found

    def the_check(conn, project, key: str) -> sqlite3.Row:
        found = conn.execute("SELECT * FROM checks WHERE project_id = ? AND key = ? AND gone_at IS NULL", (project["id"], key)).fetchone()
        if not found:
            raise HTTPException(404)
        return found

    def apply_files(conn, project_slug: str, key: str | None = None) -> None:
        """Take over a file that was just written, approve what its owner typed in, and check it right away."""
        now = int(time.time())
        projects.sync(conn, config.project_dir, now)
        project = the_project(conn, project_slug)
        ids = []
        if key:
            projects.approve(conn, project["id"], now, key)
            ids = [r[0] for r in conn.execute("SELECT id FROM checks WHERE project_id = ? AND key = ?", (project["id"], key))]
        checker.look_again(ids)

    def read_check(form, taken: set[str], key: str | None = None) -> projects.CheckDef:
        """A check from a browser form, where everything is text."""
        kind = types().get(form.get("type", ""))
        if not kind:
            raise BadSetting("type", "setting.type", name="")
        given = {"type": kind.name, "label": (form.get("label") or "").strip() or text.t(f"check.{kind.name}.name")}
        given["id"] = key or projects.slugify(given["label"], taken)
        for name in ("affects", "every") if not kind.fixed_every else ("affects",):
            given[name] = form.get(name, "")
        for setting in kind.settings:
            given[setting.name] = (form.get(setting.name) == "on") if setting.kind == "yes" else form.get(setting.name, "")
        return projects.clean_check(given, taken)

    def say_problem(exc: BadSetting) -> tuple[str, str]:
        return text.t(exc.key, **exc.args_), exc.name

    def check_form(request, user, status: int = 200, **more):
        kind = types().get(more.get("kind") or "") or types()["web"]
        groups = [(s, [k for k in types().values() if k.section == s and not k.guided and not (more.get("new") and k.name == "contract")]) for s in ("app", "network", "machine")]
        contacts = type(kind).target is not CheckType.target or type(kind).targets is not CheckType.targets
        return page(request, "check_form.html", status, user=user, here="home", groups=groups, contacts=contacts,
                    advanced=["label", "every", *(s.name for s in kind.settings if s.advanced)], **{**more, "kind": kind})

    @app.get("/projects/new")
    def new_project(request: Request, user: User, type: str = ""):
        if type not in types():
            return page(request, "add.html", user=user, here="home")
        if type == "proxmox":
            return RedirectResponse("/homelab/proxmox", 303)
        if type == "contract":
            return page(request, "smart.html", user=user, here="home", form={})
        return check_form(request, user, kind=type, new=True, form={}, action="/projects/new")

    @app.post("/projects/new")
    async def create_project(request: Request, conn: Db, user: User):
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        taken = {r[0] for r in conn.execute("SELECT slug FROM projects")}
        try:
            name = projects.short(Setting("name", required=True).clean(form.get("name", "").strip()), "name")
            group = projects.short(Setting("group").clean(form.get("group")), "group")
            check = read_check(form, set())
            link = ""
            if check.type == "web":  # opening the page you check is the most useful link to start with
                link = form["url"].strip()
            slug = projects.create(config.project_dir, name, {"link": link, "group": group}, check, taken)
        except BadSetting as exc:
            problem, field = say_problem(exc)
            return check_form(request, user, 400, kind=form.get("type"), new=True, form=form, action="/projects/new", problem=problem, wrong=field)
        apply_files(conn, slug, check.key)
        activity.note(conn, user["name"], "project_add", address_of(request), name=the_project(conn, slug)["name"])
        return RedirectResponse(f"/projects/{slug}", 303)

    def project_page(request, conn, user, slug: str, status: int = 200, **more):
        project, now = the_project(conn, slug), int(time.time())
        checks = view.checks_of(conn, project, now)
        return page(request, more.pop("template", "project.html"), status, user=user, here="home", project=project, checks=checks,
                    state=view.project_status(project, checks), problem=text.problem_with(json.loads(project["problem"])) if project["problem"] else "",
                    changes=view.recent_changes(conn, project["id"]), now=now, types=list(types().values()),
                    needs=view.needs_of(conn, project, now), news=view.came_and_went(conn, project["id"], now),
                    calm=view.calm(conn, now).get(project["id"]), calm_own=trouble.maintenance(conn, now, project["id"]) is not None, lengths=list(trouble.LENGTHS),
                    incidents=trouble.problems(conn, project["id"], 5), cause=view.causes(conn).get(project["id"]),
                    link_out=view.ProjectView(project, "", checks).link, building=village.small(view.ProjectView(project, view.project_status(project, checks), view.flat(checks))), versions=plug.versions(conn, slug) if not more.get("live") else [],
                    file_name=f"{slug}.toml", file_gone=not project["file_hash"], **more)

    @app.get("/projects/{slug}")
    def project_view(request: Request, conn: Db, user: User, slug: str):
        return project_page(request, conn, user, slug)

    @app.get("/projects/{slug}/live")
    def project_live(request: Request, conn: Db, user: User, slug: str):
        return project_page(request, conn, user, slug, template="_checks.html", live=True)

    def change_file(request, conn, user, slug: str, seen: str, change, key: str | None = None):
        """Change a project file, or explain why not. Returns a page to show, or None if it went well."""
        try:
            before = projects.edit(config.project_dir, slug, seen, change)
            plug.remember(conn, slug, user["name"], before)
        except projects.FileProblem as exc:
            projects.sync(conn, config.project_dir, int(time.time()))
            return page(request, "message.html", 409, user=user, title=text.t("file.broken"),
                        body=text.problem_with(json.loads(exc.as_json())), back=f"/projects/{slug}")
        except FileNotFoundError:
            projects.sync(conn, config.project_dir, int(time.time()))
            return page(request, "message.html", 409, user=user, title=text.t("file.gone"), body=text.t("file.gone_body"), back=f"/projects/{slug}")
        apply_files(conn, slug, key)
        return None

    def current_file(slug: str) -> tuple[str, str]:
        try:
            raw = projects.read(config.project_dir, slug)
        except OSError:
            return "", ""
        return projects.digest(raw), raw.decode("utf-8", "replace")

    @app.get("/projects/{slug}/edit")
    def edit_project(request: Request, conn: Db, user: User, slug: str):
        project = the_project(conn, slug)
        form = {"name": project["name"], "description": project["description"], "link": project["link"], "group": project["grp"], "alerts": project["alerts"], "building": project["building"], "colour": project["colour"]}
        chosen = [r[0] for r in conn.execute("SELECT needs FROM dependencies WHERE project_id = ?", (project["id"],))]
        return project_form(request, conn, user, project, form=form, chosen=chosen, seen=project["file_hash"])

    def project_form(request, conn, user, project, status: int = 200, **more):
        others = conn.execute("SELECT slug, name FROM projects WHERE state != 'archived' AND slug != ? ORDER BY name COLLATE NOCASE",
                              (project["slug"],)).fetchall()
        return page(request, "project_form.html", status, user=user, here="home", project=project, others=others, kinds=village.choices(view.ProjectView(project, "", view.flat(view.checks_of(conn, project, int(time.time()))))), colours=COLOURS, defs=Markup(scene.DEFS), **more)

    @app.post("/projects/{slug}/edit")
    async def save_project(request: Request, conn: Db, user: User, slug: str):
        project = the_project(conn, slug)
        sent = await request.form()
        form, chosen = {k: v for k, v in sent.items() if isinstance(v, str)}, [n for n in sent.getlist("needs") if isinstance(n, str)]
        shown = {r[0] for r in conn.execute("SELECT slug FROM projects WHERE state != 'archived'")}
        # A name in the file that this form couldn't show must not disappear by saving the form.
        chosen += [r[0] for r in conn.execute("SELECT needs FROM dependencies WHERE project_id = ?", (project["id"],)) if r[0] not in shown]
        try:
            values = {f.name: projects.short(f.clean(form.get(f.name, "").strip()), f.name) for f in projects.FIELDS}
            values["alerts"] = projects.clean_alerts(form.get("alerts", ""))
            values["building"], values["colour"] = projects.clean_look(form.get("building", ""), form.get("colour", ""))
            values["depends_on"] = projects.clean_needs(chosen, slug)
            if other := projects.would_circle(conn, slug, chosen):
                raise BadSetting("depends_on", "setting.circle", name=the_project(conn, other)["name"])
        except BadSetting as exc:
            problem, field = say_problem(exc)
            return project_form(request, conn, user, project, 400, form=form, chosen=chosen, seen=form.get("seen", ""), problem=problem, wrong=field)
        try:
            failed = change_file(request, conn, user, slug, form.get("seen", ""), projects.set_values(values))
        except projects.Changed:
            seen, now_in_file = current_file(slug)
            return project_form(request, conn, user, project, 409, form=form, chosen=chosen, seen=seen, problem=text.t("file.changed"), other=now_in_file)
        if not failed:
            activity.note(conn, user["name"], "project_edit", address_of(request), name=values["name"])
        return failed or RedirectResponse(f"/projects/{slug}", 303)

    @app.post("/projects/{slug}/state")
    def project_state(request: Request, conn: Db, user: User, slug: str, state: Annotated[str, Form()]):
        project = the_project(conn, slug)
        if state not in projects.STATES:
            raise HTTPException(404)
        if not project["file_hash"] and state != "archived":
            projects.rebuild(conn, config.project_dir, slug)
        failed = change_file(request, conn, user, slug, "", projects.set_values({"state": "" if state == "active" else state}))
        if not failed:
            activity.note(conn, user["name"], f"project_{state}", address_of(request), name=project["name"])
        return failed or RedirectResponse("/archive" if state == "archived" else f"/projects/{slug}", 303)

    @app.get("/archive")
    def archive(request: Request, conn: Db, user: User):
        found = conn.execute("SELECT * FROM projects WHERE state = 'archived' ORDER BY name COLLATE NOCASE").fetchall()
        return page(request, "archive.html", user=user, here="settings", projects=found)

    # --- checks -------------------------------------------------------------------------------

    @app.get("/projects/{slug}/checks/new")
    def new_check(request: Request, conn: Db, user: User, slug: str, type: str = "web"):
        project = the_project(conn, slug)
        return check_form(request, user, kind=type, project=project, form={}, seen=project["file_hash"], action=f"/projects/{slug}/checks/new")

    @app.get("/projects/{slug}/checks/{key}")
    def edit_check(request: Request, conn: Db, user: User, slug: str, key: str):
        project = the_project(conn, slug)
        check = the_check(conn, project, key)
        form = {"label": check["label"], "affects": check["affects"], "every": projects.duration(check["every"])}
        form.update({k: ("on" if v is True else "" if v is False else str(v)) for k, v in json.loads(check["config"]).items()})
        return check_form(request, user, kind=check["type"], project=project, check=check, form=form, seen=project["file_hash"],
                          has_token=conn.execute("SELECT 1 FROM tokens WHERE check_id = ?", (check["id"],)).fetchone() is not None,
                          action=f"/projects/{slug}/checks/{key}")

    async def save_check(request, conn, user, slug: str, key: str | None):
        project = the_project(conn, slug)
        old = the_check(conn, project, key) if key else None
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        if old:
            form["type"] = old["type"]
        # Never reuse the id of a removed check: its history belongs to something else.
        taken = set() if old else {r[0] for r in conn.execute("SELECT key FROM checks WHERE project_id = ?", (project["id"],))}
        token = form.pop("token", "")
        again = {"kind": form.get("type"), "project": project, "check": old, "form": form, "action": request.url.path}
        try:
            check = read_check(form, taken, key)
            token = tokens.clean(token)
            if token is None:
                raise BadSetting("token", "setting.token")
        except BadSetting as exc:
            problem, field = say_problem(exc)
            return check_form(request, user, 400, seen=form.get("seen", ""), problem=problem, wrong=field, **again)
        try:
            failed = change_file(request, conn, user, slug, form.get("seen", ""), projects.put_check(check), check.key)
        except projects.Changed:
            seen, now_in_file = current_file(slug)
            return check_form(request, user, 409, seen=seen, problem=text.t("file.changed"), other=now_in_file, **again)
        if not failed and types()[check.type].takes_token:
            keep_token(conn, project["id"], check, token, form.get("no_token") == "on")
        if not failed:
            activity.note(conn, user["name"], "check_edit" if old else "check_add", address_of(request), name=project["name"], check=check.label)
        return failed or RedirectResponse(f"/projects/{slug}", 303)

    def keep_token(conn, project_id: int, check: projects.CheckDef, token: str, forget: bool = False) -> None:
        check_id = conn.execute("SELECT id FROM checks WHERE project_id = ? AND key = ?", (project_id, check.key)).fetchone()[0]
        if token:
            tokens.put(conn, vault, check_id, types()[check.type].target(check.config), token)
        elif forget:
            tokens.drop(conn, check_id)
        checker.look_again([check_id])

    @app.post("/projects/{slug}/checks/new")
    async def add_check(request: Request, conn: Db, user: User, slug: str):
        return await save_check(request, conn, user, slug, None)

    @app.post("/projects/{slug}/checks/{key}")
    async def change_check(request: Request, conn: Db, user: User, slug: str, key: str):
        return await save_check(request, conn, user, slug, key)

    @app.post("/projects/{slug}/checks/{key}/remove")
    def remove_check(request: Request, conn: Db, user: User, slug: str, key: str):
        project = the_project(conn, slug)
        check = the_check(conn, project, key)
        failed = change_file(request, conn, user, slug, "", projects.drop_check(key))
        if not failed:
            activity.note(conn, user["name"], "check_remove", address_of(request), name=project["name"], check=check["label"])
        return failed or RedirectResponse(f"/projects/{slug}", 303)

    @app.post("/projects/{slug}/checks/{key}/approve")
    def approve_check(request: Request, conn: Db, user: User, slug: str, key: str, address: Annotated[str, Form()]):
        project = the_project(conn, slug)
        check = the_check(conn, project, key)
        target = shown_target(types()[check["type"]].targets(json.loads(check["config"])))
        # Approve exactly what was on the screen, not what the file says by now.
        if target and address == target:
            projects.approve(conn, project["id"], int(time.time()), key)
            activity.note(conn, user["name"], "approve", address_of(request), name=project["name"], where=address)
            checker.look_again([check["id"]])
        return RedirectResponse(f"/projects/{slug}", 303)

    @app.post("/projects/{slug}/checks/{key}/run")
    def run_now(conn: Db, user: User, slug: str, key: str):
        checker.look_again([the_check(conn, the_project(conn, slug), key)["id"]])
        return RedirectResponse(f"/projects/{slug}", 303)

    @app.post("/projects/{slug}/checks/{key}/link")
    def new_link(request: Request, conn: Db, user: User, slug: str, key: str):
        check = the_check(conn, the_project(conn, slug), key)
        if check["type"] != "heartbeat":
            raise HTTPException(404)
        token, now = secrets.token_urlsafe(24), int(time.time())
        conn.execute("INSERT INTO push_links (check_id, token_hash, created_at) VALUES (?, ?, ?) "
                     "ON CONFLICT (check_id) DO UPDATE SET token_hash = excluded.token_hash, created_at = excluded.created_at",
                     (check["id"], auth.digest(token), now))
        # The page is drawn before the checker gets to it, and shouldn't still say there is no link.
        conn.execute("UPDATE check_state SET message = 'heartbeat.waiting' WHERE check_id = ? AND message = 'heartbeat.no_link'", (check["id"],))
        activity.note(conn, user["name"], "link", address_of(request), name=slug)
        checker.look_again([check["id"]])
        return project_page(request, conn, user, slug, link=f"{request.url.scheme}://{request.url.netloc}/push/{token}", link_for=check["label"])

    @app.api_route("/push/{token}", methods=["GET", "POST"])
    async def push(request: Request, token: str, status: str = "ok"):
        body = b""
        async for piece in request.stream():
            body += piece
            if len(body) > contract.MOST_BYTES:
                return PlainTextResponse("that is too much, 64 KB at most\n", 413)
        return await run_in_threadpool(take_push, token, status, body)

    def take_push(token: str, status: str, body: bytes) -> PlainTextResponse:
        conn, now = open_db(), int(time.time())
        try:
            link = conn.execute("SELECT c.* FROM push_links l JOIN checks c ON c.id = l.check_id WHERE l.token_hash = ? AND c.gone_at IS NULL",
                                (auth.digest(token),)).fetchone()
            if not link:
                return PlainTextResponse("this link is not in use\n", 404)
            report = None
            if body.lstrip()[:1] == b"{":  # some tools always send a body, so anything else is ignored
                try:
                    report = contract.read(body)
                except contract.Invalid as exc:
                    words = [text.t(f"contract.bad.{p.key}", **p.as_args()) for p in exc.problems]
                    return PlainTextResponse("\n".join(["this is not a valid status page:", *words, ""]), 422)
                status = report.status
            if status not in STATUSES or status == "unknown" and not report:
                return PlainTextResponse("status must be ok, degraded or down\n", 422)
            with database.transaction(conn):
                conn.execute("UPDATE push_links SET last_at = ?, last_status = ? WHERE check_id = ?", (now, status, link["id"]))
                if conn.execute("SELECT state FROM projects WHERE id = ?", (link["project_id"],)).fetchone()[0] == "active":
                    if report:
                        reports.take(conn, link, report, now, confirm=False)
                    else:
                        reports.silence(conn, link, now, confirm=False)  # this call says nothing about the parts
        finally:
            conn.close()
        checker.look_again([link["id"]])
        return PlainTextResponse("thanks\n")

    # --- settings -----------------------------------------------------------------------------

    def settings_page(request, conn, user, status: int = 200, **more):
        sizes = {"database": sum(p.stat().st_size for e in ("", "-wal") if (p := Path(f"{config.db_path}{e}")).exists()) / 1e6,
                 "backups": sum(f.stat().st_size for f in config.backup_dir.glob("*.tar.gz")) / 1e6 if config.backup_dir.is_dir() else 0}
        gaps = conn.execute("SELECT * FROM own_gaps ORDER BY id DESC LIMIT 5").fetchall()
        archived = conn.execute("SELECT count(*) FROM projects WHERE state = 'archived'").fetchone()[0]
        return page(request, "settings.html", status, user=user, here="settings", sizes=sizes, gaps=gaps, archived=archived,
                    outside=trouble.outside.state(conn, vault, int(time.time())), memory=view.memory_mb(), places=homelab.own_addresses(), port=config.port, folder=str(config.project_dir), watching=watching(), **more)

    @app.get("/settings")
    def settings_view(request: Request, conn: Db, user: User, saved: int = 0):
        return settings_page(request, conn, user, done=text.t("account.changed") if saved else "")

    @app.post("/settings/look")
    def settings_look(user: User, look: Annotated[str, Form()]):
        reply = RedirectResponse("/settings", 303)
        if look in ("light", "dark"):
            reply.set_cookie(LOOK, look, max_age=5 * 365 * 86400, samesite="lax", httponly=True, secure=config.secure_cookie)
        else:
            reply.delete_cookie(LOOK)
        return reply

    common = SimpleNamespace(config=config, vault=vault, page=page, Db=Db, User=User, address=address_of, settings_page=settings_page,
                             the_project=the_project, apply_files=apply_files, keep_token=keep_token, say_problem=say_problem, checker=checker, change_file=change_file)
    account.routes(app, common)
    about.routes(app, common)
    plug.routes(app, common)
    trouble.routes(app, common)
    homelab.routes(app, common)
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
    return app
