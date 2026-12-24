"""Homelab: machines, internet and power on one page, and the steps to connect each of them."""
import fcntl
import ipaddress
import json
import socket
import sqlite3
import struct
import time
from types import SimpleNamespace
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from app import activity, projects, tokens
from app.checks import net, proxmox, speed, types
from app.checks.base import BadSetting, Context
from app.homelab import drops, links, power
from app.web import chart, text, view

KINDS = {"proxmox": 0, "machine": 1, "exporter": 2, "ups": 3}
SPEEDS = ("6h", "1d", "7d")


def cards(conn: sqlite3.Connection, now: int) -> list[dict]:
    """Every machine that tells about itself, with its numbers and what runs on it."""
    found = []
    for p in conn.execute("SELECT DISTINCT p.* FROM projects p JOIN checks c ON c.project_id = p.id WHERE p.state != 'archived' AND c.gone_at IS NULL "
                          f"AND c.type IN ({', '.join('?' * len(KINDS))}) ORDER BY p.name COLLATE NOCASE", tuple(KINDS)).fetchall():
        for c in view.checks_of(conn, p, now):
            if c.type not in KINDS:
                continue
            numbers = {m["key"]: m for m in c.metrics}
            guests = []
            for part in c.parts:
                name = part.key.split("/", 1)[1]
                if name.startswith("vm-"):
                    guests.append({"part": part, "cpu": numbers.get(f"{name}.cpu"), "memory": numbers.get(f"{name}.memory")})
            found.append({"project": p, "check": c, "guests": guests, "numbers": [m for m in c.metrics if "." not in m["key"]],
                          "status": "paused" if p["state"] != "active" else view.worst([x.state.status for x in view.flat([c])]),
                          "trouble": [x for x in c.parts if x.state.status != "ok" and not x.key.split("/", 1)[1].startswith("vm-")]})
    return sorted(found, key=lambda f: KINDS[f["check"].type])


def internet(conn: sqlite3.Connection, now: int) -> dict | None:
    row = conn.execute("SELECT c.id, c.key, p.slug, p.state FROM checks c JOIN projects p ON p.id = c.project_id WHERE c.type = 'internet' AND c.gone_at IS NULL "
                       "AND p.state != 'archived' ORDER BY p.state != 'active', c.id LIMIT 1").fetchone()
    if not row:
        return None
    project = conn.execute("SELECT * FROM projects WHERE slug = ?", (row["slug"],)).fetchone()
    checks = view.checks_of(conn, project, now)
    connection = conn.execute("SELECT id FROM checks WHERE parent_id = ? AND key = ?", (row["id"], f"{row['key']}/connection")).fetchone()
    all_ = drops.drops(conn, connection["id"], now, now - 365 * 86400) if connection else []
    tests = [c for c in checks if c.type == "speed"]
    return {"project": project, "check": next(c for c in checks if c.key == row["key"]), "drops": all_[:10], "months": drops.months(all_),
            "charts": chart.charts_of(conn, row["id"], now, 1, ("delay", "loss")), "tests": tests,
            "uses": [(c, speed.monthly(c.every, json.loads(conn.execute("SELECT config FROM checks WHERE project_id = ? AND key = ?", (project["id"], c.key)).fetchone()[0])["megabytes"])) for c in tests]}


def own_addresses() -> list[tuple[str, str]]:
    """Where other devices can find this machine: address, and whether that is at home or over Tailscale."""
    found = []
    for _, name in socket.if_nameindex():
        if name.startswith(("lo", "docker", "br-", "veth", "virbr")):
            continue
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                found.append(socket.inet_ntoa(fcntl.ioctl(s, 0x8915, struct.pack("256s", name[:15].encode()))[20:24]))  # SIOCGIFADDR
        except OSError:
            continue
    return [(ip, "tailscale" if ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10") else "home") for ip in dict.fromkeys(found)]


def routes(app: FastAPI, c: SimpleNamespace) -> None:
    config, page, Db, User = c.config, c.page, c.Db, c.User

    def home_context(conn, now: int) -> dict:
        events = power.latest(conn)
        last = next((e for e in events if e["back_at"] and now - e["back_at"] < 7 * 86400), None)
        found = cards(conn, now)
        have = {f["check"].type for f in found}
        return {"cards": found, "have": have, "net": internet(conn, now), "events": events, "months": power.months(conn), "last": last,
                "back": power.came_back(conn, last) if last else None, "ups": "ups" in have, "links": links.suggest(conn)}

    @app.get("/homelab")
    def homelab(request: Request, conn: Db, user: User):
        return page(request, "homelab.html", user=user, here="homelab", **home_context(conn, int(time.time())))

    @app.get("/homelab/live")
    def homelab_live(request: Request, conn: Db, user: User):
        return page(request, "_homelab.html", user=user, here="homelab", **home_context(conn, int(time.time())))

    def create(request, conn, user, name: str, group: str, given: dict, link: str = "") -> tuple[str, projects.CheckDef]:
        check = projects.clean_check({"id": given["type"], "label": text.t(f"check.{given['type']}.name"), **given})
        taken = {r[0] for r in conn.execute("SELECT slug FROM projects")}
        slug = projects.create(config.project_dir, name, {"group": group, "link": link}, check, taken)
        c.apply_files(conn, slug, check.key)
        activity.note(conn, user["name"], "project_add", c.address(request), name=name)
        return slug, check

    @app.post("/homelab/watch")
    def watch(request: Request, conn: Db, user: User, what: Annotated[str, Form()]):
        if what not in ("machine", "internet"):
            raise HTTPException(404)
        if not links.by_type(conn, what):
            create(request, conn, user, text.t(f"homelab.{what}"), text.t("nav.homelab"), {"type": what})
        return RedirectResponse("/homelab", 303)

    # --- Proxmox ------------------------------------------------------------------------------

    def proxmox_page(request, user, status: int = 200, **more):
        return page(request, "proxmox.html", status, user=user, here="homelab", **{"form": {}, "step": 1, **more})

    @app.get("/homelab/proxmox")
    def proxmox_start(request: Request, user: User):
        return proxmox_page(request, user)

    def read_host(typed: str) -> str:
        typed = typed.strip().rstrip("/")
        if not typed:
            raise BadSetting("url", "setting.required")
        url = typed if "://" in typed else f"https://{typed}"
        proxmox.CHECK.clean({"url": url})
        parts = urlsplit(url)
        host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
        return f"https://{host}:{parts.port or 8006}"

    @app.post("/homelab/proxmox")
    async def proxmox_find(request: Request, user: User, url: Annotated[str, Form()] = ""):
        try:
            url = read_host(url)
            host, port = proxmox.CHECK.target({"url": url})
        except BadSetting as exc:
            problem, wrong = c.say_problem(exc)
            return proxmox_page(request, user, 400, form={"url": url}, problem=problem, wrong=wrong)
        mark = ""
        try:
            try:
                await net.certificate(host, port, 6, verify=True)
            except net.ssl.SSLCertVerificationError:  # the usual case: Proxmox made its own
                mark = net.fingerprint(await net.certificate(host, port, 6))
        except net.ssl.SSLError:
            return proxmox_page(request, user, 422, form={"url": url}, problem=text.t("proxmox.not_https"), wrong="url")
        except (OSError, TimeoutError, net.NoAddress, net.Forbidden):
            return proxmox_page(request, user, 422, form={"url": url}, problem=text.t("proxmox.no_answer", where=f"{host}:{port}"), wrong="url")
        return proxmox_page(request, user, step=2, form={"url": url, "fingerprint": mark})

    @app.post("/homelab/proxmox/token")
    async def proxmox_connect(request: Request, conn: Db, user: User):
        form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        shown = {"url": form.get("url", ""), "fingerprint": form.get("fingerprint", "")}
        token = tokens.clean(form.get("token", "")) or ""

        def again(problem: str, wrong: str = "token", **more):
            return proxmox_page(request, user, 422, step=2, form=shown, problem=problem, wrong=wrong, **more)
        try:
            given = {"type": "proxmox", "url": read_host(shown["url"]), "fingerprint": shown["fingerprint"], "backups": form.get("backups", "").strip()}
            check = proxmox.CHECK.clean({k: v for k, v in given.items() if k != "type"})
        except BadSetting as exc:
            return again(*c.say_problem(exc))
        if shown["fingerprint"] and form.get("same") != "on":
            return again(text.t("proxmox.compare_first"), "same")
        # A real try: the token has to work, and must not be able to change anything.
        result = await proxmox.CHECK.run(check, Context(int(time.time()), token=token))
        if not result.report:
            hint = f"{result.message}.try"
            return again(text.say(result.message, result.args) + (" " + text.say(hint, result.args) if text.has(hint) else ""), detail=result.detail)
        found = links.by_type(conn, "proxmox")
        name = "Proxmox" if not found else f"Proxmox {len(found) + 1}"
        slug, made = create(request, conn, user, name, text.t("nav.homelab"), given, given["url"])
        c.keep_token(conn, c.the_project(conn, slug)["id"], made, token)
        return RedirectResponse("/homelab", 303)

    # --- speed test ---------------------------------------------------------------------------

    @app.get("/homelab/speed")
    def speed_page(request: Request, conn: Db, user: User):
        if not internet(conn, int(time.time())):
            return RedirectResponse("/homelab", 303)
        return page(request, "speed.html", user=user, here="homelab", choices=[(s, speed.monthly(projects.seconds(s))) for s in SPEEDS], size=speed.MEGABYTES,
                    host=urlsplit(speed.URL).hostname)

    @app.post("/homelab/speed")
    def speed_on(request: Request, conn: Db, user: User, every: Annotated[str, Form()]):
        found = internet(conn, int(time.time()))
        if every not in SPEEDS or not found:
            raise HTTPException(404)
        slug = found["project"]["slug"]
        if not found["tests"]:
            taken = {r[0] for r in conn.execute("SELECT key FROM checks WHERE project_id = ?", (found["project"]["id"],))}
            label = text.t("check.speed.name")
            check = projects.clean_check({"id": projects.slugify("speed", taken), "type": "speed", "label": label, "every": every})
            if failed := c.change_file(request, conn, user, slug, "", projects.put_check(check), check.key):
                return failed
            activity.note(conn, user["name"], "check_add", c.address(request), name=found["project"]["name"], check=label)
        return RedirectResponse("/homelab#internet", 303)

    # --- links between projects ---------------------------------------------------------------

    @app.post("/homelab/links")
    async def link(request: Request, conn: Db, user: User):
        chosen = {v for v in (await request.form()).getlist("link") if isinstance(v, str)}
        refused = []
        for one in links.suggest(conn):
            if f"{one['slug']} {one['needs']}" not in chosen:
                refused.append((one["slug"], one["needs"]))
                continue
            project = c.the_project(conn, one["slug"])
            needs = [r[0] for r in conn.execute("SELECT needs FROM dependencies WHERE project_id = ?", (project["id"],))] + [one["needs"]]
            if projects.would_circle(conn, one["slug"], needs):
                continue
            if failed := c.change_file(request, conn, user, one["slug"], "", projects.set_values({"depends_on": needs})):
                return failed
            activity.note(conn, user["name"], "project_edit", c.address(request), name=project["name"])
        links.refuse(conn, refused)
        return RedirectResponse("/homelab", 303)

    # --- charts -------------------------------------------------------------------------------

    @app.get("/projects/{slug}/checks/{key}/charts")
    def charts(request: Request, conn: Db, user: User, slug: str, key: str, days: int = 1):
        project = c.the_project(conn, slug)
        check = conn.execute("SELECT * FROM checks WHERE project_id = ? AND key = ? AND gone_at IS NULL", (project["id"], key)).fetchone()
        if not check:
            raise HTTPException(404)
        days = days if days in chart.DAYS else 1
        return page(request, "charts.html", user=user, here="homelab" if types()[check["type"]].section != "app" else "home", project=project, check=check, days=days, choices=chart.DAYS,
                    charts=chart.charts_of(conn, check["id"], int(time.time()), days))

    # --- where to find this page --------------------------------------------------------------

    @app.post("/settings/connection")
    async def connection(request: Request, conn: Db, user: User):
        """What can be tested from here. The last step, another device, can only be tried from there."""
        found = []
        for ip, _ in own_addresses():
            try:
                reply = await net.fetch(f"http://{ip}:{config.port}/alive", 4, 20)
                found.append((ip, reply.code == 200))
            except net.TROUBLE:
                found.append((ip, False))
        return c.settings_page(request, conn, user, tried=found)
