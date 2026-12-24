"""The About page: version, what is new, and updating."""
import time
from types import SimpleNamespace
from typing import Annotated

from fastapi import FastAPI, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app import activity, updates
from app import db as database
from app.config import VERSION
from app.web import text

ANSWER_WITHIN = 30  # seconds the helper gets to show a sign of life


def routes(app: FastAPI, c: SimpleNamespace) -> None:
    config, page, Db, User = c.config, c.page, c.Db, c.User

    def progress(conn) -> dict:
        """What to tell someone who is waiting."""
        state, asked = updates.state(config), int(database.setting(conn, "update_asked_at", "0"))
        if state["started"] < asked - 2:  # still about an earlier update
            state = {**state, "phase": "checking" if time.time() - asked < ANSWER_WITHIN else "silent", "problem": ""}
        elif state["phase"] in updates.BUSY and time.time() - state["at"] > 1200:
            state["phase"] = "silent"
        return {**state, "busy": state["phase"] in updates.BUSY, "words": words(state)}

    def words(state: dict) -> str:
        if state["phase"] == "none":
            return ""
        why = f"update.why.{state['problem']}"
        return text.t(f"update.phase.{state['phase']}", old=state["from"], new=state["to"], why=text.t(why) if text.has(why) else "").strip()

    def about_page(request, conn, user, status: int = 200, **more):
        release, problem = updates.available(conn), database.setting(conn, "update_problem")
        return page(request, "about.html", status, user=user, here="about", release=release, installed=updates.notes_of(VERSION),
                    checked=int(database.setting(conn, "update_checked_at", "0")), look_problem=text.t(f"update.look.{problem}") if problem else "",
                    state=progress(conn), options={name: updates.option(conn, name) for name in updates.OPTIONS}, **more)

    @app.get("/about")
    def about(request: Request, conn: Db, user: User):
        return about_page(request, conn, user)

    @app.post("/about/check")
    def check(request: Request, conn: Db, user: User):
        updates.look(conn, int(time.time()))
        return RedirectResponse("/about", 303)

    @app.post("/about/options")
    def options(request: Request, conn: Db, user: User, update_look: Annotated[str, Form()] = "", update_auto: Annotated[str, Form()] = "",
                update_test: Annotated[str, Form()] = ""):
        given = {"update_look": update_look, "update_auto": update_auto, "update_test": update_test}
        test_before = updates.option(conn, "update_test")
        with database.transaction(conn):
            for name, value in given.items():
                database.put_setting(conn, name, "1" if value == "on" else "0")
            if test_before != updates.option(conn, "update_test"):  # the known newest version may not fit any more
                database.put_setting(conn, "update_newest", "")
                database.put_setting(conn, "update_checked_at", 0)
            activity.note(conn, user["name"], "update_options", c.address(request))
        return RedirectResponse("/about", 303)

    @app.post("/about/update")
    def update(request: Request, conn: Db, user: User):
        release = updates.available(conn)
        if not release:
            return RedirectResponse("/about", 303)
        if not progress(conn)["busy"]:
            try:
                updates.ask(config, conn, int(time.time()))
            except updates.NoHelper:
                return about_page(request, conn, user, 503, problem=text.t("update.no_helper"))
            activity.note(conn, user["name"], "update_asked", c.address(request), new=release.version)
        return RedirectResponse("/about/updating", 303)

    @app.get("/about/updating")
    def updating(request: Request, conn: Db, user: User):
        return page(request, "updating.html", user=user, here="about", state=progress(conn))

    @app.get("/about/progress")
    def progress_now(conn: Db, user: User):
        state = progress(conn)
        return JSONResponse({"busy": state["busy"], "words": state["words"]})
