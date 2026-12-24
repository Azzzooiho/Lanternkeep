"""Problems, alerts, maintenance and the outside watcher in the browser."""
import json
import sqlite3
import time
from types import SimpleNamespace
from typing import Annotated

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from app import activity, alerts, outside
from app import db as database
from app.channels import channels
from app.checks.base import BadSetting, Setting
from app.engine import incidents
from app.web import text

LENGTHS = {"30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400, "8h": 28800, "1d": 86400}
MOST_NOTE = 2000
PAST = 50


def one(row: sqlite3.Row) -> dict:
    return {**dict(row), "args": json.loads(row["args"])}


def problems(conn: sqlite3.Connection, project_id: int | None = None, past: int = PAST) -> tuple[list[dict], list[dict]]:
    """Open problems and earlier ones, of everything or of one project, with the other projects they touched."""
    where = "" if project_id is None else "AND id IN (SELECT m.incident_id FROM incident_checks m JOIN checks c ON c.id = m.check_id WHERE c.project_id = :project)"
    values = {"project": project_id, "past": past}
    found = ([one(r) for r in conn.execute(f"SELECT * FROM incidents WHERE ended_at IS NULL {where} ORDER BY started_at DESC, id DESC", values)],
             [one(r) for r in conn.execute(f"SELECT * FROM incidents WHERE ended_at IS NOT NULL {where} ORDER BY ended_at DESC, id DESC LIMIT :past", values)])
    for i in (*found[0], *found[1]):
        i["others"] = alerts.others(conn, i)
        i["lasted"] = max(0, (i["ended_at"] or int(time.time())) - i["started_at"])
    return found


def maintenance(conn: sqlite3.Connection, now: int, project_id: int | None = None) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM maintenance WHERE project_id IS ? AND started_at <= ? AND ends_at > ? ORDER BY ends_at DESC", (project_id, now, now)).fetchone()


def hints(conn: sqlite3.Connection, vault, now: int) -> list[dict]:
    """What stands between the owner and hearing about problems."""
    found = []
    ways = conn.execute("SELECT * FROM channels ORDER BY name").fetchall()
    if not ways:
        found.append({"bad": False, "key": "hint.no_alerts", "url": "/settings/alerts", "link": "hint.set_up"})
    for w in ways:
        if w["failing_since"]:
            found.append({"bad": True, "key": "hint.alerts_failing", "url": "/settings/alerts", "link": "hint.look", "name": text.t(f"channel.{w['name']}.name")})
    last = conn.execute("SELECT * FROM power_events WHERE back_at > ? AND kind != 'restart' ORDER BY back_at DESC LIMIT 1", (now - 86400,)).fetchone()
    if last:
        found.append({"bad": False, "key": "hint.power", "url": "/homelab#power", "link": "hint.look"})
    watcher = outside.state(conn, vault, now)
    if not watcher["set"]:
        found.append({"bad": False, "key": "hint.no_outside", "url": "/settings/outside", "link": "hint.set_up"})
    elif watcher["late"]:
        found.append({"bad": True, "key": "hint.outside_failing", "url": "/settings/outside", "link": "hint.look"})
    elif watcher["pause"]:
        found.append({"bad": False, "key": "hint.outside_test", "url": "/settings/outside", "link": "hint.look"})
    return found


def routes(app: FastAPI, c: SimpleNamespace) -> None:
    vault, page, Db, User = c.vault, c.page, c.Db, c.User

    # --- problems -----------------------------------------------------------------------------

    def the_incident(conn, number: int) -> sqlite3.Row:
        found = conn.execute("SELECT * FROM incidents WHERE id = ?", (number,)).fetchone()
        if not found:
            raise HTTPException(404)
        return found

    @app.get("/incidents")
    def incident_list(request: Request, conn: Db, user: User):
        now = int(time.time())
        going, past = problems(conn)
        partly = conn.execute("SELECT m.ends_at, p.name, p.slug FROM maintenance m JOIN projects p ON p.id = m.project_id WHERE m.started_at <= ? AND m.ends_at > ? "
                              "ORDER BY m.ends_at", (now, now)).fetchall()
        return page(request, "incidents.html", user=user, here="incidents", going=going, past=past, calm=maintenance(conn, now), partly=partly, lengths=list(LENGTHS))

    @app.get("/incidents/{number}")
    def incident_view(request: Request, conn: Db, user: User, number: int, wrong: str = ""):
        i = one(the_incident(conn, number))
        parts = conn.execute("SELECT m.*, c.label, c.key, c.gone_at, p.name, p.slug FROM incident_checks m JOIN checks c ON c.id = m.check_id JOIN projects p ON p.id = c.project_id "
                             "WHERE m.incident_id = ? ORDER BY m.failed_at, m.check_id", (number,)).fetchall()
        events = [one(r) for r in conn.execute("SELECT * FROM incident_events WHERE incident_id = ? ORDER BY at, id", (number,))]
        i["others"] = alerts.others(conn, i)
        i["lasted"] = max(0, (i["ended_at"] or int(time.time())) - i["started_at"])
        slug = conn.execute("SELECT slug FROM projects WHERE id = ?", (i["project_id"],)).fetchone()
        return page(request, "incident.html", user=user, here="incidents", i=i, parts=parts, events=events, slug=slug[0] if slug else "", most=MOST_NOTE,
                    wait=not i["ended_at"] and not any(not p["recovered_at"] for p in parts), problem=text.t("note.long", n=MOST_NOTE) if wrong else "")

    @app.post("/incidents/{number}/notes")
    def add_note(conn: Db, user: User, number: int, note: Annotated[str, Form()] = ""):
        the_incident(conn, number)
        note = note.replace("\r\n", "\n").strip()
        if len(note) > MOST_NOTE:
            return RedirectResponse(f"/incidents/{number}?wrong=long", 303)
        if note:
            incidents.event(conn, number, int(time.time()), "note", who=user["name"], note=note)
        return RedirectResponse(f"/incidents/{number}#notes", 303)

    @app.post("/incidents/{number}/notes/{event}/remove")
    def remove_note(conn: Db, user: User, number: int, event: int):
        conn.execute("DELETE FROM incident_events WHERE id = ? AND incident_id = ? AND kind = 'note'", (event, number))
        return RedirectResponse(f"/incidents/{number}#notes", 303)

    # --- maintenance --------------------------------------------------------------------------

    @app.post("/maintenance")
    def change_maintenance(request: Request, conn: Db, user: User, length: Annotated[str, Form()], slug: Annotated[str, Form()] = ""):
        project, now = c.the_project(conn, slug) if slug else None, int(time.time())
        if length != "end" and length not in LENGTHS:
            raise HTTPException(404)
        with database.transaction(conn):
            conn.execute("DELETE FROM maintenance WHERE project_id IS ?", (project["id"] if project else None,))
            if length != "end":
                conn.execute("INSERT INTO maintenance (project_id, started_at, ends_at, who) VALUES (?, ?, ?, ?)",
                             (project["id"] if project else None, now, now + LENGTHS[length], user["name"]))
        what = "calm_end" if length == "end" else "calm"
        activity.note(conn, user["name"], what if project else f"{what}_all", c.address(request), **({"name": project["name"]} if project else {}),
                      **({} if length == "end" else {"until": text.exact(now + LENGTHS[length])}))
        c.checker.look_again()
        return RedirectResponse(f"/projects/{slug}" if slug else "/incidents", 303)

    # --- alerts -------------------------------------------------------------------------------

    def alert_page(request, conn, user, status: int = 200, **more):
        rows = {r["name"]: r for r in conn.execute("SELECT * FROM channels")}
        options = more.pop("form", None) or {k: alerts.option(conn, k) for k in alerts.DEFAULTS}
        return page(request, "alerts.html", status, user=user, here="settings", ways=[(ch, rows.get(name)) for name, ch in channels().items()], options=options, **more)

    @app.get("/settings/alerts")
    def alert_settings(request: Request, conn: Db, user: User, done: str = ""):
        return alert_page(request, conn, user, done=text.t(f"alerts.{done}") if done in ("saved", "removed") else "")

    @app.post("/settings/alerts")
    async def save_options(request: Request, conn: Db, user: User):
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        new = {k: ("1" if form.get(k) == "on" else "0") if k in ("alert_quiet", "alert_break") else form.get(k, "").strip() for k in alerts.DEFAULTS}
        for k in ("alert_quiet_from", "alert_quiet_to", "alert_digest"):
            try:
                alerts.minutes(new[k])
            except ValueError:
                return alert_page(request, conn, user, 400, form=new, problem=text.t("alerts.bad_time"), wrong=k)
        with database.transaction(conn):
            for k, v in new.items():
                database.put_setting(conn, k, v)
        activity.note(conn, user["name"], "alert_options", c.address(request))
        return RedirectResponse("/settings/alerts?done=saved", 303)

    def the_channel(name: str):
        if name not in channels():
            raise HTTPException(404)
        return channels()[name]

    def is_set(conn, name: str) -> bool:
        return conn.execute("SELECT 1 FROM channels WHERE name = ?", (name,)).fetchone() is not None

    @app.get("/settings/alerts/{name}")
    def channel_view(request: Request, conn: Db, user: User, name: str):
        return page(request, "channel.html", user=user, here="settings", way=the_channel(name), is_set=is_set(conn, name), form={})

    @app.post("/settings/alerts/{name}")
    async def save_channel(request: Request, conn: Db, user: User, name: str):
        way, form = the_channel(name), {k: v.strip() for k, v in (await request.form()).items() if isinstance(v, str)}
        try:
            config = way.clean(form)
        except BadSetting as exc:
            problem, wrong = c.say_problem(exc)
            # What was typed isn't put back: it may be a secret.
            return page(request, "channel.html", 400, user=user, here="settings", way=way, is_set=is_set(conn, name), problem=problem, wrong=wrong)
        alerts.save(conn, vault, name, config)
        activity.note(conn, user["name"], "channel", c.address(request), way=text.t(f"channel.{name}.name"))
        return RedirectResponse("/settings/alerts?done=saved", 303)

    @app.post("/settings/alerts/{name}/test")
    async def test_channel(request: Request, conn: Db, user: User, name: str):
        the_channel(name)
        if not is_set(conn, name):
            raise HTTPException(404)
        wrong, where = await alerts.test(conn, vault, name, int(time.time())), text.t(f"channel.{name}.name")
        if wrong:
            return alert_page(request, conn, user, 502, problem=f"{text.t('alerts.test_failed', name=where)} {text.t(f'channel.error.{wrong}')}")
        return alert_page(request, conn, user, done=text.t("alerts.test_sent", name=where))

    @app.post("/settings/alerts/{name}/remove")
    def remove_channel(request: Request, conn: Db, user: User, name: str):
        the_channel(name)
        alerts.remove(conn, name)
        activity.note(conn, user["name"], "channel_gone", c.address(request), way=text.t(f"channel.{name}.name"))
        return RedirectResponse("/settings/alerts?done=removed", 303)

    # --- the outside watcher ------------------------------------------------------------------

    def outside_page(request, conn, user, status: int = 200, **more):
        return page(request, "outside.html", status, user=user, here="settings", state=outside.state(conn, vault, int(time.time())), **more)

    @app.get("/settings/outside")
    def outside_view(request: Request, conn: Db, user: User):
        return outside_page(request, conn, user)

    async def call_now(request, conn, user):
        problem = await outside.ping(outside.link(conn, vault))
        outside.note(conn, int(time.time()), problem)
        if problem:
            return outside_page(request, conn, user, 502, problem=text.t(f"outside.error.{problem}"))
        return outside_page(request, conn, user, done=text.t("outside.works"))

    @app.post("/settings/outside")
    async def save_outside(request: Request, conn: Db, user: User, url: Annotated[str, Form()] = ""):
        try:
            url = Setting("url", "url", required=True).clean(url.strip())
        except BadSetting as exc:
            return outside_page(request, conn, user, 400, problem=c.say_problem(exc)[0], wrong="url")
        outside.save(conn, vault, url)
        activity.note(conn, user["name"], "outside", c.address(request))
        return await call_now(request, conn, user)

    @app.post("/settings/outside/{what}")
    async def outside_do(request: Request, conn: Db, user: User, what: str):
        now = int(time.time())
        if what == "remove":
            outside.remove(conn)
            activity.note(conn, user["name"], "outside_gone", c.address(request))
            return RedirectResponse("/settings/outside", 303)
        if what not in ("test", "alarm", "resume") or not outside.link(conn, vault):
            raise HTTPException(404)
        if what == "alarm":
            database.put_setting(conn, "outside_pause", now + outside.PAUSE)
            activity.note(conn, user["name"], "outside_alarm", c.address(request))
            return RedirectResponse("/settings/outside", 303)
        database.put_setting(conn, "outside_pause", 0)
        return await call_now(request, conn, user)
