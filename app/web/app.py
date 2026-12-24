"""The web app: wiring, security checks and pages."""
import json
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import backup, projects
from app import db as database
from app.checks import types
from app.checks.base import STATUSES, BadSetting, Setting
from app.config import PRODUCT_NAME, VERSION, Config
from app.engine.checker import Checker
from app.web import auth, text, view

HERE = Path(__file__).parent
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
# Cookies are shared by every app on the same machine, whatever its port, so these names must be our own.
LOOK = "tower_look"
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
    finally:
        first.close()
    checker = Checker(open_db, config.project_dir)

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
    templates.env.globals.update(t=text.t, has=text.has, say=text.say, ago=text.ago, exact=text.exact, every=text.every,
                                 app_name=PRODUCT_NAME, version=VERSION)

    # --- security -----------------------------------------------------------------------------

    @app.middleware("http")
    async def guard(request: Request, call_next):
        address = request.client.host if request.client else ""
        if not config.allow_public and not auth.is_local_address(address):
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
        return templates.TemplateResponse(
            request, template, {"look": look if look in ("light", "dark") else "", **context}, status_code=status)

    def signed_in(token: str) -> RedirectResponse:
        reply = RedirectResponse("/", 303)
        reply.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_LIFE, httponly=True, samesite="lax", secure=config.secure_cookie)
        return reply

    # --- account ------------------------------------------------------------------------------

    def has_account(conn) -> bool:
        return conn.execute("SELECT 1 FROM users").fetchone() is not None

    def password_problem(password: str, again: str) -> str:
        key = ("account.too_short" if len(password) < auth.MIN_PASSWORD else "account.too_long" if len(password) > 500
               else "account.no_match" if password != again else "")
        return text.t(key, n=auth.MIN_PASSWORD) if key else ""

    @app.get("/alive")
    def alive(conn: Db):
        conn.execute("SELECT 1 FROM users").fetchone()
        if config.run_checker and not checker.alive:
            return PlainTextResponse("the checker stopped", 503)
        return PlainTextResponse("ok")

    @app.get("/start")
    def start_form(request: Request, conn: Db):
        return RedirectResponse("/login", 303) if has_account(conn) else page(request, "start.html")

    @app.post("/start")
    def start(request: Request, conn: Db, password: Annotated[str, Form()], again: Annotated[str, Form()], name: Annotated[str, Form()] = ""):
        if has_account(conn):
            return RedirectResponse("/login", 303)
        name = name.strip()
        problem = password_problem(password, again) if 1 <= len(name) <= 40 else text.t("start.need_name")
        if problem:
            return page(request, "start.html", 400, name=name, problem=problem)
        hashed, now = auth.hash_password(password), int(time.time())
        with database.transaction(conn):
            if has_account(conn):  # two people pressing the button at once
                return RedirectResponse("/login", 303)
            user_id = conn.execute("INSERT INTO users (name, password_hash, created_at) VALUES (?, ?, ?)", (name, hashed, now)).lastrowid
            token = auth.new_session(conn, user_id, now)
        return signed_in(token)

    @app.get("/login")
    def login_form(request: Request, conn: Db):
        return page(request, "login.html") if has_account(conn) else RedirectResponse("/start", 303)

    @app.post("/login")
    def login(request: Request, conn: Db, name: Annotated[str, Form()] = "", password: Annotated[str, Form()] = ""):
        now, address = int(time.time()), request.client.host if request.client else ""
        if auth.too_many_attempts(conn, address, now):
            return page(request, "login.html", 429, name=name, problem=text.t("login.too_many"))
        token = auth.log_in(conn, name, password[:500], address, now)
        if not token:
            return page(request, "login.html", 401, name=name, problem=text.t("login.wrong"))
        return signed_in(token)

    @app.post("/logout")
    def logout(request: Request, conn: Db, user: User):
        auth.log_out(conn, request.cookies[auth.COOKIE])
        reply = RedirectResponse("/login", 303)
        reply.delete_cookie(auth.COOKIE)
        return reply

    # --- home ---------------------------------------------------------------------------------

    def watching() -> bool:
        return checker.alive or not config.run_checker

    def home_page(request, conn, user, template: str, sort: str):
        now = int(time.time())
        sort = sort if sort in view.SORTS else "status"
        found = view.overview(conn, now, sort)
        return page(request, template, user=user, here="home", projects=found, sort=sort, sorts=view.SORTS,
                    headline=view.headline(found, watching()), misnamed=projects.misnamed(config.project_dir))

    @app.get("/")
    def home(request: Request, conn: Db, user: User, sort: str = "status"):
        return home_page(request, conn, user, "home.html", sort)

    @app.get("/list")
    def home_list(request: Request, conn: Db, user: User, sort: str = "status"):
        return home_page(request, conn, user, "_list.html", sort)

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
        return page(request, "check_form.html", status, user=user, here="home", types=list(types().values()), **{**more, "kind": kind})

    @app.get("/projects/new")
    def new_project(request: Request, user: User, type: str = "web"):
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
            if form.get("url"):  # opening the page you check is the most useful link to start with
                link = form["url"].strip()
            slug = projects.create(config.project_dir, name, {"link": link, "group": group}, check, taken)
        except BadSetting as exc:
            problem, field = say_problem(exc)
            return check_form(request, user, 400, kind=form.get("type"), new=True, form=form, action="/projects/new", problem=problem, wrong=field)
        apply_files(conn, slug, check.key)
        return RedirectResponse(f"/projects/{slug}", 303)

    def project_page(request, conn, user, slug: str, status: int = 200, **more):
        project, now = the_project(conn, slug), int(time.time())
        checks = view.checks_of(conn, project, now)
        return page(request, more.pop("template", "project.html"), status, user=user, here="home", project=project, checks=checks,
                    state=view.project_status(project, checks), problem=text.problem_with(json.loads(project["problem"])) if project["problem"] else "",
                    changes=view.recent_changes(conn, project["id"]), now=now, types=list(types().values()),
                    file_name=f"{slug}.toml", file_gone=not project["file_hash"], **more)

    @app.get("/projects/{slug}")
    def project_view(request: Request, conn: Db, user: User, slug: str):
        return project_page(request, conn, user, slug)

    @app.get("/projects/{slug}/live")
    def project_live(request: Request, conn: Db, user: User, slug: str):
        return project_page(request, conn, user, slug, template="_checks.html")

    def change_file(request, conn, user, slug: str, seen: str, change, key: str | None = None):
        """Change a project file, or explain why not. Returns a page to show, or None if it went well."""
        try:
            projects.edit(config.project_dir, slug, seen, change)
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
        form = {"name": project["name"], "description": project["description"], "link": project["link"], "group": project["grp"]}
        return page(request, "project_form.html", user=user, here="home", project=project, form=form, seen=project["file_hash"])

    @app.post("/projects/{slug}/edit")
    async def save_project(request: Request, conn: Db, user: User, slug: str):
        project = the_project(conn, slug)
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        try:
            values = {f.name: projects.short(f.clean(form.get(f.name, "").strip()), f.name) for f in projects.FIELDS}
        except BadSetting as exc:
            problem, field = say_problem(exc)
            return page(request, "project_form.html", 400, user=user, here="home", project=project, form=form, seen=form.get("seen", ""),
                        problem=problem, wrong=field)
        try:
            failed = change_file(request, conn, user, slug, form.get("seen", ""), projects.set_values(values))
        except projects.Changed:
            seen, now_in_file = current_file(slug)
            return page(request, "project_form.html", 409, user=user, here="home", project=project, form=form, seen=seen,
                        problem=text.t("file.changed"), other=now_in_file)
        return failed or RedirectResponse(f"/projects/{slug}", 303)

    @app.post("/projects/{slug}/state")
    def project_state(request: Request, conn: Db, user: User, slug: str, state: Annotated[str, Form()]):
        project = the_project(conn, slug)
        if state not in projects.STATES:
            raise HTTPException(404)
        if not project["file_hash"] and state != "archived":
            projects.rebuild(conn, config.project_dir, slug)
        failed = change_file(request, conn, user, slug, "", projects.set_values({"state": "" if state == "active" else state}))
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
                          action=f"/projects/{slug}/checks/{key}")

    async def save_check(request, conn, user, slug: str, key: str | None):
        project = the_project(conn, slug)
        old = the_check(conn, project, key) if key else None
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        if old:
            form["type"] = old["type"]
        # Never reuse the id of a removed check: its history belongs to something else.
        taken = set() if old else {r[0] for r in conn.execute("SELECT key FROM checks WHERE project_id = ?", (project["id"],))}
        again = {"kind": form.get("type"), "project": project, "check": old, "form": form, "action": request.url.path}
        try:
            check = read_check(form, taken, key)
        except BadSetting as exc:
            problem, field = say_problem(exc)
            return check_form(request, user, 400, seen=form.get("seen", ""), problem=problem, wrong=field, **again)
        try:
            failed = change_file(request, conn, user, slug, form.get("seen", ""), projects.put_check(check), check.key)
        except projects.Changed:
            seen, now_in_file = current_file(slug)
            return check_form(request, user, 409, seen=seen, problem=text.t("file.changed"), other=now_in_file, **again)
        return failed or RedirectResponse(f"/projects/{slug}", 303)

    @app.post("/projects/{slug}/checks/new")
    async def add_check(request: Request, conn: Db, user: User, slug: str):
        return await save_check(request, conn, user, slug, None)

    @app.post("/projects/{slug}/checks/{key}")
    async def change_check(request: Request, conn: Db, user: User, slug: str, key: str):
        return await save_check(request, conn, user, slug, key)

    @app.post("/projects/{slug}/checks/{key}/remove")
    def remove_check(request: Request, conn: Db, user: User, slug: str, key: str):
        the_check(conn, the_project(conn, slug), key)
        return change_file(request, conn, user, slug, "", projects.drop_check(key)) or RedirectResponse(f"/projects/{slug}", 303)

    @app.post("/projects/{slug}/checks/{key}/approve")
    def approve_check(conn: Db, user: User, slug: str, key: str, address: Annotated[str, Form()]):
        project = the_project(conn, slug)
        check = the_check(conn, project, key)
        target = types()[check["type"]].target(json.loads(check["config"]))
        # Approve exactly what was on the screen, not what the file says by now.
        if target and address == f"{target[0]}:{target[1]}":
            projects.approve(conn, project["id"], int(time.time()), key)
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
        checker.look_again([check["id"]])
        return project_page(request, conn, user, slug, link=f"{request.url.scheme}://{request.url.netloc}/push/{token}", link_for=check["label"])

    @app.api_route("/push/{token}", methods=["GET", "POST"])
    def push(conn: Db, token: str, status: str = "ok"):
        if status not in STATUSES or status == "unknown":
            return PlainTextResponse("status must be ok, degraded or down\n", 422)
        with database.transaction(conn):
            link = conn.execute(
                "SELECT l.check_id FROM push_links l JOIN checks c ON c.id = l.check_id WHERE l.token_hash = ? AND c.gone_at IS NULL",
                (auth.digest(token),)).fetchone()
            if link:
                conn.execute("UPDATE push_links SET last_at = ?, last_status = ? WHERE check_id = ?", (int(time.time()), status, link[0]))
        if not link:
            return PlainTextResponse("this link is not in use\n", 404)
        checker.look_again([link[0]])
        return PlainTextResponse("thanks\n")

    # --- settings -----------------------------------------------------------------------------

    def settings_page(request, conn, user, status: int = 200, **more):
        sizes = {"database": sum(p.stat().st_size for e in ("", "-wal") if (p := Path(f"{config.db_path}{e}")).exists()) / 1e6,
                 "backups": sum(f.stat().st_size for f in config.backup_dir.glob("*.tar.gz")) / 1e6 if config.backup_dir.is_dir() else 0}
        gaps = conn.execute("SELECT * FROM own_gaps ORDER BY id DESC LIMIT 5").fetchall()
        archived = conn.execute("SELECT count(*) FROM projects WHERE state = 'archived'").fetchone()[0]
        return page(request, "settings.html", status, user=user, here="settings", sizes=sizes, gaps=gaps, archived=archived,
                    memory=view.memory_mb(), folder=str(config.project_dir), watching=watching(), **more)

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

    @app.post("/settings/password")
    def settings_password(request: Request, conn: Db, user: User, current: Annotated[str, Form()] = "",
                          password: Annotated[str, Form()] = "", again: Annotated[str, Form()] = ""):
        stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
        now, address = int(time.time()), request.client.host if request.client else ""
        if auth.too_many_attempts(conn, address, now):
            return settings_page(request, conn, user, 429, problem=text.t("login.too_many"))
        if not auth.check_password(current[:500], stored):
            conn.execute("INSERT INTO login_attempts (address, at) VALUES (?, ?)", (address, now))
            return settings_page(request, conn, user, 400, problem=text.t("account.wrong_current"))
        if problem := password_problem(password, again):
            return settings_page(request, conn, user, 400, problem=problem)
        auth.set_password(conn, user["id"], password)
        reply = signed_in(auth.new_session(conn, user["id"], now))
        reply.headers["location"] = "/settings?saved=1"
        return reply

    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
    return app
