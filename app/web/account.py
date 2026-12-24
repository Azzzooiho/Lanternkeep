"""First account, login, two-step login, password and activity."""
import time
from types import SimpleNamespace
from typing import Annotated

import segno
from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse

from app import activity
from app import db as database
from app.config import PRODUCT_NAME
from app.vault import Unreadable
from app.web import auth, text


def routes(app: FastAPI, c: SimpleNamespace) -> None:
    config, vault, page, Db, User = c.config, c.vault, c.page, c.Db, c.User

    def has_account(conn) -> bool:
        return conn.execute("SELECT 1 FROM users").fetchone() is not None

    def password_problem(password: str, again: str) -> str:
        key = ("account.too_short" if len(password) < auth.MIN_PASSWORD else "account.too_long" if len(password) > 500
               else "account.no_match" if password != again else "")
        return text.t(key, n=auth.MIN_PASSWORD) if key else ""

    def right_password(conn, user, typed: str, address: str, now: int) -> str:
        """Ask for the password again before something important. Returns what is wrong."""
        if auth.too_many_attempts(conn, address, now):
            return text.t("login.too_many")
        stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
        if not auth.check_password(typed[:500], stored):
            auth.wrong_try(conn, address, now)
            return text.t("account.wrong_current")
        return ""

    def signed_in(token: str, where: str = "/") -> RedirectResponse:
        reply = RedirectResponse(where, 303)
        reply.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_LIFE, httponly=True, samesite="lax", secure=config.secure_cookie)
        reply.delete_cookie(auth.HALF_COOKIE)
        return reply

    @app.get("/start")
    def start_form(request: Request, conn: Db):
        return RedirectResponse("/login", 303) if has_account(conn) else page(request, "start.html")

    @app.post("/start")
    def start(request: Request, conn: Db, code: Annotated[str, Form()] = "", name: Annotated[str, Form()] = "",
              password: Annotated[str, Form()] = "", again: Annotated[str, Form()] = ""):
        if has_account(conn):
            return RedirectResponse("/login", 303)
        now, address, name = int(time.time()), c.address(request), name.strip()
        if auth.too_many_attempts(conn, address, now):
            return page(request, "start.html", 429, name=name, problem=text.t("login.too_many"))
        if not auth.same_code(code, auth.setup_code(config.setup_code_path)):
            auth.wrong_try(conn, address, now)
            return page(request, "start.html", 400, name=name, problem=text.t("start.wrong_code"))
        problem = password_problem(password, again) if 1 <= len(name) <= 40 else text.t("start.need_name")
        if problem:
            return page(request, "start.html", 400, name=name, code=code, problem=problem)
        hashed = auth.hash_password(password)
        with database.transaction(conn):
            if has_account(conn):  # two people pressing the button at once
                return RedirectResponse("/login", 303)
            user_id = conn.execute("INSERT INTO users (name, password_hash, created_at) VALUES (?, ?, ?)", (name, hashed, now)).lastrowid
            token = auth.finish_login(conn, user_id, address, now)
            activity.note(conn, name, "account", address)
        config.setup_code_path.unlink(missing_ok=True)
        return signed_in(token)

    @app.get("/login")
    def login_form(request: Request, conn: Db):
        return page(request, "login.html") if has_account(conn) else RedirectResponse("/start", 303)

    @app.post("/login")
    def login(request: Request, conn: Db, name: Annotated[str, Form()] = "", password: Annotated[str, Form()] = ""):
        now, address = int(time.time()), c.address(request)
        if auth.too_many_attempts(conn, address, now):
            return page(request, "login.html", 429, name=name, problem=text.t("login.too_many"))
        user = auth.check_login(conn, name, password[:500], address, now)
        if not user:
            activity.note(conn, "", "login_wrong", address)  # not the typed name: people sometimes type a password there
            return page(request, "login.html", 401, name=name, problem=text.t("login.wrong"))
        if user["totp_sealed"]:
            reply = RedirectResponse("/login/code", 303)
            reply.set_cookie(auth.HALF_COOKIE, auth.new_half_login(conn, user["id"], now), max_age=auth.HALF_LIFE, httponly=True,
                             samesite="lax", secure=config.secure_cookie)
            return reply
        activity.note(conn, user["name"], "login", address)
        return signed_in(auth.finish_login(conn, user["id"], address, now))

    @app.get("/login/code")
    def code_form(request: Request, conn: Db):
        waiting = auth.half_login(conn, request.cookies.get(auth.HALF_COOKIE), int(time.time()))
        return page(request, "code.html") if waiting else RedirectResponse("/login", 303)

    @app.post("/login/code")
    def login_code(request: Request, conn: Db, code: Annotated[str, Form()] = ""):
        now, address, half = int(time.time()), c.address(request), request.cookies.get(auth.HALF_COOKIE)
        user = auth.half_login(conn, half, now)
        if not user:
            return RedirectResponse("/login", 303)
        if auth.too_many_attempts(conn, address, now):
            return page(request, "code.html", 429, problem=text.t("login.too_many"))
        how = auth.check_second_step(conn, vault, user, code[:50], now)
        if not how:
            auth.wrong_try(conn, address, now)
            activity.note(conn, "", "code_wrong", address)
            return page(request, "code.html", 401, problem=text.t("code.wrong"))
        auth.end_half_login(conn, half)
        left = conn.execute("SELECT count(*) FROM recovery_codes WHERE user_id = ?", (user["id"],)).fetchone()[0]
        activity.note(conn, user["name"], "login" if how == "app" else "login_recovery", address, **({} if how == "app" else {"n": left}))
        return signed_in(auth.finish_login(conn, user["id"], address, now), "/" if how == "app" else "/settings/two-step")

    @app.post("/logout")
    def logout(request: Request, conn: Db, user: User):
        auth.log_out(conn, request.cookies[auth.COOKIE])
        activity.note(conn, user["name"], "logout", c.address(request))
        reply = RedirectResponse("/login", 303)
        reply.delete_cookie(auth.COOKIE)
        return reply

    @app.post("/settings/password")
    def settings_password(request: Request, conn: Db, user: User, current: Annotated[str, Form()] = "",
                          password: Annotated[str, Form()] = "", again: Annotated[str, Form()] = ""):
        now, address = int(time.time()), c.address(request)
        if problem := right_password(conn, user, current, address, now) or password_problem(password, again):
            return c.settings_page(request, conn, user, 400, problem=problem)
        auth.set_password(conn, user["id"], password)
        activity.note(conn, user["name"], "password", address)
        return signed_in(auth.new_session(conn, user["id"], now), "/settings?saved=1")

    # --- two-step login -----------------------------------------------------------------------

    def two_step_page(request, conn, user, status: int = 200, sealed: str = "", **more):
        left = conn.execute("SELECT count(*) FROM recovery_codes WHERE user_id = ?", (user["id"],)).fetchone()[0]
        if user["two_step"]:
            return page(request, "two_step.html", status, user=user, here="settings", left=left, **more)
        purpose = f"totp-new:{user['id']}"
        try:
            secret = vault.open(sealed, purpose) if sealed else auth.new_totp_secret()
        except Unreadable:
            sealed, secret = "", auth.new_totp_secret()
        picture = segno.make(f"otpauth://totp/{PRODUCT_NAME}?secret={secret}&issuer={PRODUCT_NAME}", error="m")
        return page(request, "two_step.html", status, user=user, here="settings", sealed=sealed or vault.seal(secret, purpose),
                    secret=" ".join(secret[i:i + 4] for i in range(0, len(secret), 4)),
                    picture=picture.svg_data_uri(scale=5, border=3, dark="#121b2b", light="#ffffff"), **more)

    @app.get("/settings/two-step")
    def two_step(request: Request, conn: Db, user: User):
        return two_step_page(request, conn, user)

    @app.post("/settings/two-step/on")
    def two_step_on(request: Request, conn: Db, user: User, sealed: Annotated[str, Form()] = "", code: Annotated[str, Form()] = "",
                    current: Annotated[str, Form()] = ""):
        now, address = int(time.time()), c.address(request)
        if user["two_step"]:
            return RedirectResponse("/settings/two-step", 303)
        if problem := right_password(conn, user, current, address, now):
            return two_step_page(request, conn, user, 400, sealed, problem=problem)
        try:
            secret = vault.open(sealed, f"totp-new:{user['id']}")
        except Unreadable:
            return two_step_page(request, conn, user, 400, problem=text.t("two.start_over"))
        step = auth.totp_step(secret, code, now)
        if not step:
            return two_step_page(request, conn, user, 400, sealed, problem=text.t("two.wrong"))
        with database.transaction(conn):
            codes = auth.turn_on_two_step(conn, vault, user["id"], secret, step)
            activity.note(conn, user["name"], "two_on", address)
        return page(request, "recovery.html", user=user, here="settings", codes=codes)

    @app.post("/settings/two-step/off")
    def two_step_off(request: Request, conn: Db, user: User, current: Annotated[str, Form()] = ""):
        now, address = int(time.time()), c.address(request)
        if problem := right_password(conn, user, current, address, now):
            return two_step_page(request, conn, user, 400, problem=problem)
        with database.transaction(conn):
            auth.turn_off_two_step(conn, user["id"])
            activity.note(conn, user["name"], "two_off", address)
        return RedirectResponse("/settings/two-step", 303)

    @app.get("/settings/activity")
    def activity_page(request: Request, conn: Db, user: User):
        return page(request, "activity.html", user=user, here="settings", found=activity.latest(conn))
