"""The homelab: remaining checks, Proxmox, machines, internet and power, all against stand-ins."""
import asyncio
import json
import os
import socket
import stat
import time

import pytest

from app import db, projects
from app.checks import backup, docker, internet, net, proxmox, service, types
from app.checks.base import BadSetting, Context
from app.engine import checker as engine
from app.engine import history
from app.homelab import drops, links, machine, power
from app.web import chart, text
from tests import fakes

DAY = 86400
NOW = 1_800_000_000


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "app.db")
    db.migrate(c)
    yield c
    c.close()


def run(name, config, **context):
    kind = types()[name]
    return asyncio.run(kind.run(kind.clean(config), Context(**{"now": int(time.time()), **context})))


def parts(result):
    return {i.id: i for i in result.report.checks}


# --- the smaller checks -------------------------------------------------------------------------


def test_a_port():
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
        assert run("port", {"host": "127.0.0.1", "port": port}).message == "port.ok"
    assert run("port", {"host": "127.0.0.1", "port": port}).message == "port.closed"
    assert run("port", {"host": "no-such-name.invalid", "port": 1}).status == "unknown"


def test_ping(monkeypatch):
    async def answer(ip, *_):
        return took
    monkeypatch.setattr(net, "ping", answer)
    for took, message in (([1, 2, 3], "ping.ok"), ([], "ping.silent"), ([900, 900], "ping.slow")):
        assert run("ping", {"host": "127.0.0.1"}).message == message

    async def refuse(*_):
        raise net.NoPing("no")
    monkeypatch.setattr(net, "ping", refuse)
    assert run("ping", {"host": "127.0.0.1"}).status == "unknown"


def test_a_real_ping_or_an_honest_no():
    try:
        took = asyncio.run(net.ping("127.0.0.1", 2, 1, 0))
    except net.NoPing:
        return
    assert len(took) == 2 and max(took) < 1000


@pytest.mark.parametrize("days, message, status", [(90, "certificate.ok", "ok"), (5, "certificate.soon", "degraded"), (-1, "certificate.expired", "down")])
def test_a_certificate(tmp_path, days, message, status):
    server = Https(tmp_path, days)
    found = run("certificate", {"host": "127.0.0.1", "port": server.port, "any_certificate": True})
    assert (found.message, found.status) == (message, status)
    if days == 90:
        assert run("certificate", {"host": "127.0.0.1", "port": server.port}).message == "certificate.not_trusted"
    server.stop()


class Https(fakes.Proxmox):
    def __init__(self, folder, days):
        super().__init__(folder)
        self.context.load_cert_chain(fakes.certificate(folder, days)[1])
        self.port = self.server.server_address[1]


def test_dns(monkeypatch):
    server = fakes.Dns({"home.example": ["192.0.2.7"], "six.example": ["2001:db8::1"]})
    monkeypatch.setattr(net, "DNS_PORT", server.port)
    ask = {"server": "127.0.0.1"}
    assert run("dns", {"host": "home.example", "expect": "192.0.2.7", **ask}).status == "ok"
    assert run("dns", {"host": "six.example", "expect": "2001:db8::1", **ask}).status == "ok"
    assert run("dns", {"host": "home.example", "expect": "192.0.2.8", **ask}).message == "dns.elsewhere"
    assert run("dns", {"host": "gone.example", **ask}).message == "dns.no_name"
    server.silent = True
    monkeypatch.setattr(net.lookup, "__defaults__", (False, 0.2))
    assert run("dns", {"host": "home.example", **ask}).message == "dns.silent"
    server.stop()


@pytest.mark.parametrize("shown, message", [
    ("LoadState=loaded\nActiveState=active\nSubState=running\nNRestarts=0\nResult=success", "service.ok"),
    ("LoadState=loaded\nActiveState=failed\nSubState=failed\nNRestarts=5\nResult=exit-code", "service.failed"),
    ("LoadState=loaded\nActiveState=inactive\nSubState=dead\nNRestarts=0\nResult=success", "service.stopped"),
    ("LoadState=loaded\nActiveState=activating\nSubState=auto-restart\nNRestarts=2\nResult=exit-code", "service.restarting"),
    ("LoadState=not-found\nActiveState=inactive\nSubState=dead\nResult=success", "service.missing")])
def test_a_service(monkeypatch, shown, message):
    async def ask(*words):
        assert words[0] == "show" and words[-2:] == ("--", "nginx.service")
        return 0, shown
    monkeypatch.setattr(service, "ask", ask)
    assert run("service", {"unit": "nginx"}).message == message


def test_a_service_that_keeps_restarting(monkeypatch):
    async def ask(*_):
        return 0, "LoadState=loaded\nActiveState=active\nSubState=running\nNRestarts=2\nResult=success"
    monkeypatch.setattr(service, "ask", ask)
    # The counter went 7, 8, then back to 0 because someone started it by hand, and is 2 now.
    assert run("service", {"unit": "nginx"}, past=lambda key, length: [(1, 7), (2, 8), (3, 0)]).message == "service.restarting"
    assert run("service", {"unit": "nginx"}, past=lambda key, length: [(1, 2)]).message == "service.ok"


@pytest.mark.parametrize("bad", ["--now", "a b", "x;reboot", "$(id)", "../x"])
def test_a_service_name_is_only_a_name(bad):
    with pytest.raises(BadSetting):
        types()["service"].clean({"unit": bad})


def test_docker(tmp_path, monkeypatch):
    file, now = tmp_path / "containers.json", int(time.time())
    monkeypatch.setattr(docker, "FILE", file)
    assert run("docker", {"container": "web"}).message == "docker.no_file"

    def write(at=now, **container):
        file.write_text(json.dumps({"at": at, "containers": [{"name": "/web", "state": "running", "health": "", "restarts": 0, "exit": 0, **container}]}))
    for change, message in (({}, "docker.ok"), ({"health": "unhealthy"}, "docker.unhealthy"), ({"state": "exited", "exit": 137}, "docker.stopped"),
                            ({"state": "restarting"}, "docker.restarting"), ({"name": "/other"}, "docker.missing"), ({"at": now - 600}, "docker.old")):
        write(**change)
        assert run("docker", {"container": "web"}).message == message, change
    for rubbish in ("", "[]", '{"at": "x", "containers": 3}', "null"):
        file.write_text(rubbish)
        assert run("docker", {"container": "web"}).status == "unknown"


def test_backup_age(tmp_path):
    folder, now = tmp_path / "b", int(time.time())
    assert run("backup", {"folder": str(folder)}).message == "backup.no_folder"
    folder.mkdir()
    assert run("backup", {"folder": str(folder)}).message == "backup.none"
    (folder / "a.tar.gz").write_bytes(b"x" * 5000)
    assert run("backup", {"folder": str(folder), "pattern": "*.tar.gz"}).message == "backup.ok"
    assert run("backup", {"folder": str(folder), "pattern": "*.zip"}).message == "backup.none"
    (folder / "a.tar.gz").write_bytes(b"")
    assert run("backup", {"folder": str(folder)}).message == "backup.small"
    os.utime(folder / "a.tar.gz", (now - 5 * DAY, now - 5 * DAY))
    found = run("backup", {"folder": str(folder)})
    assert found.message == "backup.old" and found.good_at == now - 5 * DAY
    for bad in ("relative", "/a/../etc"):
        with pytest.raises(BadSetting):
            types()["backup"].clean({"folder": bad})


# --- Proxmox ------------------------------------------------------------------------------------


@pytest.fixture
def pve(tmp_path):
    fake = fakes.Proxmox(tmp_path)
    proxmox.CHECK._hosts.clear()
    yield fake
    fake.stop()


def look(fake, token=fakes.TOKEN, mark=None, **more):
    mark = mark if mark is not None else net.fingerprint(net.ssl.PEM_cert_to_DER_cert(fake.path.read_text().split("-----BEGIN PRIVATE")[0]))
    return run("proxmox", {"url": fake.url, "fingerprint": mark, **more}, token=token)


@pytest.mark.parametrize("version, message", [("8.4.14", "proxmox.old"), ("9.1.2", "proxmox.up")])
def test_proxmox(tmp_path, version, message):
    fake = fakes.Proxmox(tmp_path, version)
    found = look(fake, backups="2d")
    seen = parts(found)
    assert found.message == message and found.report.version == version
    assert {k: v.key for k, v in seen.items()} == {
        "cpu": "machine.cpu_ok", "memory": "machine.memory_ok", "disk-root": "machine.disk_ok", "health-nvme0n1": "proxmox.disk_ok",
        "vm-101": "proxmox.vm_up", "vm-102": "proxmox.vm_up", "vm-200": "proxmox.vm_off", "storage-local-lvm": "machine.disk_ok", "backups": "proxmox.backup_ok"}
    assert all(i.status == "ok" for i in seen.values())
    assert found.facts["host_clean"] is True and abs(found.facts["host_booted_at"] - (time.time() - 40 * DAY)) < 5
    assert "SECRET123" not in repr(found)  # serial numbers stay out
    assert all(text.has(i.key) for i in seen.values())
    fake.stop()


def test_what_goes_wrong_on_proxmox(pve):
    pve.vm[102], pve.health, pve.root_used = "stopped", "FAILED", 97e9
    pve.tasks.append(pve.task("vzdump", int(time.time()) - 600, "job errors"))
    seen = parts(look(pve, backups="2d"))
    assert {k for k, v in seen.items() if v.status == "down"} == {"vm-102", "health-nvme0n1", "disk-root", "backups"}
    pve.health, pve.wearout = "PASSED", 4
    proxmox.CHECK._hosts.clear()
    assert parts(look(pve))["health-nvme0n1"].key == "proxmox.disk_worn"


@pytest.mark.parametrize("rights, message", [
    ({"/": {**fakes.AUDITOR, "VM.PowerMgmt": 1}}, "proxmox.too_much"), ({"/": fakes.AUDITOR, "/vms/101": {"VM.Audit": 1, "VM.Console": 0}}, "proxmox.too_much"),
    ({}, "proxmox.no_rights"), ({"/vms": {"VM.Audit": 1}}, "proxmox.no_rights")])
def test_only_a_token_that_can_only_look(pve, rights, message):
    pve.rights = rights
    found = look(pve)
    assert found.message == message and not found.report
    assert not any("cluster" in p for p in pve.asked)  # nothing else was asked with it


def test_the_token_only_goes_to_the_confirmed_server(pve, tmp_path):
    assert look(pve, mark=":".join(["AB"] * 32)).message == "proxmox.other_certificate"
    assert not pve.asked
    mark = net.fingerprint(net.ssl.PEM_cert_to_DER_cert(pve.path.read_text().split("-----BEGIN PRIVATE")[0]))
    assert look(pve).report
    pve.new_certificate(tmp_path)
    before = len(pve.asked)
    for _ in range(3):
        assert look(pve, mark=mark).status in ("unknown", "degraded")
    assert len(pve.asked) == before
    assert look(pve, mark="").message == "web.certificate"  # not trusted, and nobody confirmed it
    assert len(pve.asked) == before


def test_proxmox_that_answers_rubbish_or_not_at_all(pve):
    pve.garbage = True
    assert look(pve).message == "proxmox.odd"
    pve.garbage = False
    assert look(pve, token=fakes.TOKEN[:-1] + "0").message == "proxmox.token"
    assert look(pve, token="abc").message == "proxmox.token_shape"
    assert look(pve, token="").message == "proxmox.no_token"
    pve.stop()
    assert look(pve).status == "down"


def test_several_hosts(tmp_path):
    fake = fakes.Proxmox(tmp_path, nodes=("one", "two"))
    fake.offline = {"two"}
    found = look(fake)
    seen = parts(found)
    assert seen["host-two"].status == "down" and seen["one-cpu"].label.startswith("one: ") and "storage-local-lvm-one" in seen and not found.facts
    fake.stop()


@pytest.mark.parametrize("tasks, clean", [([("startall", 100), ("stopall", 900)], True), ([("startall", 100)], False), ([("stopall", 50), ("startall", 100)], False), ([], None)])
def test_whether_a_host_was_shut_down_properly(tasks, clean):
    assert proxmox.stopped_tidily([{"type": k, "starttime": t} for k, t in tasks] + [{"type": "startall", "starttime": 1020}], 1000) is clean


# --- machines -----------------------------------------------------------------------------------


def growth(days, per_day, start=50, wobble=0.0):
    return [(NOW - days * DAY + h * 3600, start + per_day * h / 24 + (wobble if h % 48 < 24 else -wobble)) for h in range(days * 24)]


@pytest.mark.parametrize("points, wanted", [
    (growth(20, 1), 30), (growth(20, 0), None), (growth(20, -1), None), (growth(5, 1), None), (growth(20, 0.01), None), (growth(20, 1, wobble=30), None),
    (growth(20, 0)[:300] + [(t, 80) for t, _ in growth(20, 0)[300:]], None)])  # one big copy isn't a trend
def test_a_disk_prediction_is_honest(points, wanted):
    found = machine.days_left(points, 100)
    assert found == wanted or wanted and abs(found - wanted) <= 1


def test_this_machine():
    found = run("machine", {})
    seen = parts(found)
    assert found.message == "machine.up" and {"cpu", "memory", "disk-root"} <= set(seen)
    for i in seen.values():
        assert "{" not in text.say(i.key, i.args)


def test_node_exporter(demo_page):
    server, page = demo_page
    page.append(fakes.EXPORTER % {"idle": 1000, "user": 100})
    page.append(fakes.EXPORTER % {"idle": 1030, "user": 130})
    types()["exporter"]._times.clear()
    found = run("exporter", {"url": server})
    numbers = {m.id: m.value for m in found.report.metrics}
    assert numbers == {"cpu": 50, "memory": 2, "disk-root": 55, "temperature": 51} and found.report.version == "6.12.0-amd64"
    page.append("<html>hello</html>")
    assert run("exporter", {"url": server}).message == "exporter.not_found"


@pytest.fixture
def demo_page():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    pages = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            body = pages.pop(0).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", pages
    server.shutdown()
    server.server_close()


def test_a_speed_test_measures_and_stops(demo_page):
    server, pages = demo_page
    pages += ["x" * 3_000_000, "short"]
    found = run("speed", {"url": server, "megabytes": 2})
    assert found.message == "speed.ok" and found.measurements["speed"][0] > 1
    assert run("speed", {"url": server}).message == "speed.refused"


# --- internet -----------------------------------------------------------------------------------


@pytest.mark.parametrize("pings, own, public, status", [
    ({"1.1.1.1", "9.9.9.9", "r"}, True, True, {"router": "ok", "connection": "ok", "dns": "ok"}),
    ({"9.9.9.9", "r"}, True, True, {"router": "ok", "connection": "ok", "dns": "ok"}),      # one address has a problem of its own
    ({"1.1.1.1", "9.9.9.9"}, True, True, {"router": "ok", "connection": "ok", "dns": "ok"}),  # a router that never answers pings
    ({"r"}, False, False, {"router": "ok", "connection": "down", "dns": "unknown"}),
    (set(), False, False, {"router": "down", "connection": "down", "dns": "unknown"}),
    ({"1.1.1.1", "9.9.9.9", "r"}, False, True, {"router": "ok", "connection": "ok", "dns": "down"})])
def test_which_part_of_the_internet_is_broken(monkeypatch, pings, own, public, status):
    async def reach(ip, count):
        return [10.0] * count if ip in pings or ip == "192.168.1.1" and "r" in pings else []

    async def answers(servers, name):
        return own if servers == ["192.168.1.1"] else public
    monkeypatch.setattr(internet, "router", lambda: "192.168.1.1")
    monkeypatch.setattr(internet, "reach", reach)
    monkeypatch.setattr(internet, "answers", answers)
    monkeypatch.setattr(net, "own_dns", lambda: ["192.168.1.1"])
    found = run("internet", {})
    assert {k: v.status for k, v in parts(found).items()} == status
    for i in found.report.checks:
        assert text.has(i.key) and (i.status in ("ok", "unknown") or text.has(f"{i.key}.try"))
    if status["connection"] == "ok":
        found = run("internet", {}, past=lambda key, length: [(1, 34.0)] * 10)
        assert parts(found)["connection"].key == "internet.lossy"


def test_drops():
    c = db.sqlite3.connect(":memory:")
    c.row_factory = db.sqlite3.Row
    c.execute("CREATE TABLE status_changes (id INTEGER PRIMARY KEY, check_id, at, status)")
    c.executemany("INSERT INTO status_changes (check_id, at, status) VALUES (1, ?, ?)",
                  [(NOW, "ok"), (NOW + 100, "down"), (NOW + 400, "ok"), (NOW + 1000, "down"), (NOW + 1100, "unknown"), (NOW + 5000, "ok"), (NOW + 6000, "down")])
    found = drops.drops(c, 1, NOW + 6060)
    assert [(d["length"], d["sure"], d["ended_at"] is None) for d in found] == [(60, True, True), (100, False, False), (300, True, False)]
    assert sum(m["n"] for m in drops.months(found)) == 3


# --- power --------------------------------------------------------------------------------------


def started(conn, last, booted, now, tidy=False):
    db.put_setting(conn, "alive_at", last)
    db.put_setting(conn, "stopped", "1" if tidy else "0")
    engine.note_time(conn, now, starting=True, booted_at=booted)


def kinds(conn):
    return [(e["kind"], e["source"]) for e in power.latest(conn)]


def test_a_power_cut_is_told_apart_from_a_restart(conn):
    started(conn, NOW, NOW + 3600, NOW + 3630)
    assert kinds(conn) == [("unsure", "estimate")]
    power.learn(conn, {"host_booted_at": NOW + 3550, "host_clean": False}, NOW + 3700)
    event = power.latest(conn)[0]
    assert event["kind"] == "cut" and event["length"] == 3550
    power.learn(conn, {"host_booted_at": NOW + 3552, "host_clean": True}, NOW + 3760)  # said once, stays said
    assert kinds(conn) == [("cut", "estimate")]
    started(conn, NOW + 9000, NOW + 9100, NOW + 9110)
    power.learn(conn, {"host_booted_at": NOW + 3550, "host_clean": False}, NOW + 9200)
    assert kinds(conn)[0][0] == "machine"
    started(conn, NOW + 20000, NOW + 20100, NOW + 20110, tidy=True)
    power.learn(conn, {"host_booted_at": NOW + 20060, "host_clean": True}, NOW + 20200)
    assert kinds(conn)[0][0] == "restart"
    assert [(m["n"], m["length"], m["estimate"]) for m in power.months(conn)] == [(1, 3550, True)]


def test_a_host_that_forgot_how_it_stopped_stays_unsure(conn):
    started(conn, NOW, NOW + 3600, NOW + 3630)
    power.learn(conn, {"host_booted_at": NOW + 3550}, NOW + 3700)
    assert kinds(conn) == [("unsure", "estimate")]


def test_restarting_only_the_app_is_not_a_power_event(conn):
    started(conn, NOW, NOW - DAY, NOW + 60)
    started(conn, NOW + 100, 0, NOW + 160)
    assert kinds(conn) == []


def test_a_ups_knows_exactly(conn):
    for at, on in ((NOW, False), (NOW + 60, True), (NOW + 80, True), (NOW + 400, False), (NOW + 420, False)):
        power.learn(conn, {"on_battery": on}, at)
    assert [(e["kind"], e["source"], e["length"]) for e in power.latest(conn)] == [("cut", "ups", 340)]
    power.learn(conn, {"on_battery": True}, NOW + 1000)
    started(conn, NOW + 2000, NOW + 5000, NOW + 5010)  # the battery ran out, and one event stays one event
    power.learn(conn, {"on_battery": False}, NOW + 5030)
    assert len(kinds(conn)) == 2 and power.latest(conn)[0]["length"] == 4030


@pytest.mark.parametrize("state, status, message, battery", [("OL", "ok", "ups.ok", False), ("OL CHRG", "ok", "ups.ok", False), ("OB DISCHRG", "down", "ups.battery", True), ("OB LB", "down", "ups.low", True)])
def test_a_ups(state, status, message, battery):
    fake = fakes.Ups()
    fake.vars["ups.status"] = state
    found = run("ups", {"host": "127.0.0.1", "port": fake.port, "ups": "home"})
    assert (found.status, found.message, found.facts) == (status, message, {"on_battery": battery})
    assert {m.id: m.value for m in found.report.metrics} == {"battery": 100, "runtime": 40, "load": 14} and fake.asked == ["LIST VAR home"]
    assert run("ups", {"host": "127.0.0.1", "port": fake.port, "ups": "other"}).message == "ups.no_ups"
    del fake.vars["ups.status"]
    assert run("ups", {"host": "127.0.0.1", "port": fake.port, "ups": "home"}).status == "unknown"
    fake.stop()
    assert run("ups", {"host": "127.0.0.1", "port": fake.port, "ups": "home"}).message == "ups.no_server"


# --- together -----------------------------------------------------------------------------------


def project(folder, slug, **check):
    folder.mkdir(exist_ok=True)
    lines = [f"{k} = {json.dumps(v)}" for k, v in {"id": "it", **check}.items()]
    (folder / f"{slug}.toml").write_text(f'name = "{slug.title()}"\n[[checks]]\n' + "\n".join(lines) + "\n")


def test_what_came_back_after_a_power_cut(conn, tmp_path):
    folder = tmp_path / "projects"
    for slug in ("one", "two", "three"):
        project(folder, slug, type="web", url="http://127.0.0.1:1/")
    projects.sync(conn, folder, NOW)
    conn.executemany("INSERT OR REPLACE INTO check_state (check_id, status, since, last_run) VALUES (?, 'ok', ?, ?)", [(n, NOW, NOW) for n in (1, 2, 3)])
    conn.execute("UPDATE check_state SET status = 'down' WHERE check_id = 3")
    started(conn, NOW, NOW + 600, NOW + 610)
    conn.execute("UPDATE check_state SET status = 'ok', last_run = ? WHERE check_id = 1", (NOW + 650,))
    event = power.latest(conn)[0]
    found = power.came_back(conn, event)
    assert [len(found[k]) for k in ("back", "not", "waiting")] == [1, 0, 1]
    conn.execute("UPDATE check_state SET status = 'down', last_run = ? WHERE check_id = 2", (NOW + 650,))
    assert [len(power.came_back(conn, event)[k]) for k in ("back", "not", "waiting")] == [1, 1, 0]


def test_links_are_suggested_and_a_no_is_remembered(conn, tmp_path):
    folder = tmp_path / "projects"
    project(folder, "app", type="web", url="http://127.0.0.1:8080/")
    project(folder, "site", type="web", url="https://example.com/")
    project(folder, "nas", type="web", url="http://nas.lan/")
    project(folder, "server", type="machine")
    project(folder, "host", type="proxmox", url="https://192.0.2.1:8006")
    project(folder, "net", type="internet")
    projects.sync(conn, folder, NOW)
    assert {(s["slug"], s["needs"]) for s in links.suggest(conn)} == {("server", "host"), ("app", "server"), ("site", "net")}
    links.refuse(conn, [("site", "net")])
    conn.execute("INSERT INTO dependencies SELECT id, 'server' FROM projects WHERE slug = 'app'")
    assert {(s["slug"], s["needs"]) for s in links.suggest(conn)} == {("server", "host")}


def test_every_address_of_a_check_needs_approval(conn, tmp_path):
    folder = tmp_path / "projects"
    project(folder, "net", type="internet")
    projects.sync(conn, folder, NOW)
    row = conn.execute("SELECT * FROM checks").fetchone()
    conn.execute("INSERT INTO approved_addresses VALUES (?, '1.1.1.1', 0, ?)", (row["project_id"], NOW))
    assert asyncio.run(engine.run_check(conn, row, NOW)).message == "check.not_approved"
    projects.approve(conn, row["project_id"], NOW, "it")
    assert conn.execute("SELECT count(*) FROM approved_addresses").fetchone()[0] == 2


def test_charts_show_gaps_and_round_numbers(conn, tmp_path):
    project(tmp_path / "projects", "x", type="web", url="http://127.0.0.1/")
    projects.sync(conn, tmp_path / "projects", NOW)
    for at in [*range(NOW - 40000, NOW - 30000, 60), *range(NOW - 20000, NOW, 60)]:
        history.record(conn, 1, at, {"response": (100 + at % 7, "ms")})
    history.tidy(conn, NOW)
    one, = chart.charts_of(conn, 1, NOW, 1)
    assert len(one.lines) == 2 and one.across[0][1] == "0" and 3 <= len(one.across) <= 6 and one.rows and len(one.points) < 400
    assert all(52 <= x <= 628 and 10 <= y <= 166 for x, y, _, _ in one.points)
    assert chart.charts_of(conn, 1, NOW, 7)


def test_the_docker_helper_only_writes_what_is_needed():
    from pathlib import Path
    script = Path("packaging/docker-list.sh")
    assert script.stat().st_mode & stat.S_IXUSR
    words = script.read_text()
    assert ".Config.Env" not in words and "$1" not in words


def test_a_dead_link_in_a_backup_folder_is_skipped(tmp_path):
    (tmp_path / "latest").symlink_to(tmp_path / "gone")
    assert run("backup", {"folder": str(tmp_path)}).message == "backup.none"
    (tmp_path / "today.tar").write_bytes(b"x" * 2000)
    assert run("backup", {"folder": str(tmp_path)}).message == "backup.ok"
