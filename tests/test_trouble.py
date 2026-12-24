"""The pages about problems, alerts, maintenance and the outside watcher, and the checker that ties them together."""
import re
import time
from pathlib import Path

import pytest

from app import alerts, db, outside, projects
from app.engine import incidents, status
from app.engine.checker import Checker
from app.vault import Vault
from app.web import text
from tests.conftest import wait_for
from tests.test_incidents import World

ROOT = Path(__file__).parent.parent


@pytest.fixture
def world(signed_in, config):
    conn = db.connect(config.db_path)
    world = World(conn)
    world.now = int(time.time())
    yield world
    conn.close()


def test_a_problem_and_its_notes(signed_in, world):
    world.project("Host")
    world.project("Magpie", needs=["Host"])
    world.set("down", "Host", "Magpie")
    home = signed_in.get("/").text
    assert "Host has a problem, and 1 project probably suffers from it" in home and "Likely because of Host." in home
    assert "Host" in signed_in.get("/incidents").text
    page = signed_in.get("/incidents/1").text
    assert "Host is the likely cause" in page and "Timeline" in page
    signed_in.post("/incidents/1/notes", data={"note": "<b>cable</b>\r\nwas loose"})
    page = signed_in.get("/incidents/1").text
    assert "&lt;b&gt;cable&lt;/b&gt;\nwas loose" in page and "<b>cable" not in page
    note = re.search(r"/notes/(\d+)/remove", page)[1]
    signed_in.post("/incidents/1/notes/1/remove")  # not a note, so it stays
    assert "Nothing answers" in signed_in.get("/incidents/1").text
    signed_in.post(f"/incidents/1/notes/{note}/remove")
    assert "cable" not in signed_in.get("/incidents/1").text
    assert "too long" in signed_in.post("/incidents/1/notes", data={"note": "x" * 2001}).text
    assert signed_in.get("/incidents/99").status_code == 404
    assert "See this problem" in signed_in.get("/projects/magpie").text
    world.set("ok", "Host", "Magpie")
    world.now += 300
    world.look()
    assert "This is over" in signed_in.get("/incidents/1").text and "Recent problems" in signed_in.get("/projects/host").text


def test_maintenance(signed_in, world):
    world.project("Host")
    world.project("Magpie", needs=["Host"])
    signed_in.post("/maintenance", data={"slug": "host", "length": "1h"})
    world.now = int(time.time())
    world.set("down", "Magpie")
    assert not world.open()
    home = signed_in.get("/").text
    assert "Magpie has a problem during maintenance" in home and "In maintenance until" in home
    assert "comes from something it needs" in signed_in.get("/projects/magpie").text and "End maintenance now" in signed_in.get("/projects/host").text
    signed_in.post("/maintenance", data={"slug": "host", "length": "end"})
    world.look()
    assert world.open()
    signed_in.post("/maintenance", data={"length": "30m"})
    signed_in.post("/maintenance", data={"length": "8h"})  # replaces it
    assert world.conn.execute("SELECT count(*), max(project_id IS NULL) FROM maintenance").fetchone()[:] == (1, 1)
    assert signed_in.post("/maintenance", data={"length": "9y"}).status_code == 404
    assert "maintenance for everything" in signed_in.get("/settings/activity").text


def test_alert_settings_never_show_the_secret(signed_in, world, demo):
    secret = "my-very-secret-topic"
    assert "address must end with a topic" in signed_in.post("/settings/alerts/ntfy", data={"url": "https://ntfy.sh/"}).text
    reply = signed_in.post("/settings/alerts/ntfy", data={"url": f"{demo.url}{secret}"})
    assert reply.status_code == 200 and "Saved." in reply.text
    for page in ("/settings/alerts", "/settings/alerts/ntfy", "/settings/activity", "/settings"):
        assert secret not in signed_in.get(page).text
    assert secret not in world.conn.execute("SELECT sealed FROM channels").fetchone()[0]
    failed = signed_in.post("/settings/alerts/ntfy/test")  # the demo server doesn't take messages
    assert failed.status_code == 502 and "didn&#39;t work" in failed.text and secret not in failed.text
    assert signed_in.post("/settings/alerts/discord/test").status_code == 404 and signed_in.get("/settings/alerts/pigeon").status_code == 404
    signed_in.post("/settings/alerts/ntfy/remove")
    assert not world.conn.execute("SELECT 1 FROM channels").fetchone()


def test_when_messages_may_come(signed_in, world):
    form = {"alert_quiet": "on", "alert_quiet_from": "23:00", "alert_quiet_to": "07:15", "alert_digest": "10:30"}
    assert "Saved." in signed_in.post("/settings/alerts", data=form).text
    assert {k: alerts.option(world.conn, k) for k in alerts.DEFAULTS} == {**form, "alert_quiet": "1", "alert_break": "0"}
    assert signed_in.post("/settings/alerts", data={**form, "alert_digest": "25:00"}).status_code == 400
    assert alerts.option(world.conn, "alert_digest") == "10:30"


def test_the_outside_watcher(signed_in, world, demo, config):
    assert "Nothing warns you yet" not in signed_in.get("/").text  # nothing is watched yet either
    world.project("Magpie")
    assert "Nothing warns you yet" in signed_in.get("/").text
    link = f"{demo.url}ping/private-uuid"
    assert "It works." in signed_in.post("/settings/outside", data={"url": link}).text
    sent = {k.lower(): v for k, v in demo.seen[-1].items()}
    assert sent["user-agent"] == "alive" and not set(sent) - {"host", "user-agent", "accept", "accept-encoding", "connection"}
    page = signed_in.get("/settings/outside").text
    assert "private-uuid" not in page and "private-uuid" not in world.conn.execute("SELECT value FROM settings WHERE name = 'outside'").fetchone()[0]
    assert "Nothing warns you yet" not in signed_in.get("/").text
    signed_in.post("/settings/outside/alarm")
    assert "No signs of life are sent until" in signed_in.get("/settings/outside").text and "being tested" in signed_in.get("/").text
    signed_in.post("/settings/outside/resume")
    assert not outside.paused(world.conn, int(time.time()))
    demo.mode = "error"
    assert signed_in.post("/settings/outside/test").status_code == 502
    db.put_setting(world.conn, "outside_failing", int(time.time()) - 700)
    assert "can&#39;t be reached" in signed_in.get("/").text
    signed_in.post("/settings/outside/remove")
    assert not world.conn.execute("SELECT 1 FROM settings WHERE name LIKE 'outside%'").fetchone()
    assert signed_in.post("/settings/outside/test").status_code == 404


def test_a_wrong_link_that_answers_200(monkeypatch):
    import asyncio

    from app.checks import net

    async def fetch(*_, **__):
        return net.Reply(200, b"OK (not found)", 1, False)
    monkeypatch.setattr(net, "fetch", fetch)
    assert asyncio.run(outside.ping("https://hc-ping.com/x")) == "wrong_link"


def test_an_alarm_test_never_lasts_after_a_wrong_clock(conn):
    db.put_setting(conn, "outside_pause", 10**10)
    assert outside.paused(conn, 10**9) == 0


def test_all_of_it_needs_a_login(browser):
    for path in ("/incidents", "/incidents/1", "/settings/alerts", "/settings/alerts/ntfy", "/settings/outside"):
        assert browser.get(path, follow_redirects=False).status_code == 303
    for path in ("/maintenance", "/settings/alerts", "/settings/alerts/ntfy/test", "/settings/outside", "/settings/outside/alarm", "/incidents/1/notes"):
        assert browser.post(path, data={"length": "1h"}, follow_redirects=False).status_code in (303, 422)


def test_the_real_checker_sends_real_messages(conn, config, demo, monkeypatch):
    """A page breaks and is repaired; the messages arrive at a real server, also across a restart."""
    import http.server
    import json
    import threading
    got = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["title"])
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
    phone = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=phone.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    for module, name, value in ((status, "RETRY_AFTER", 0.1), (incidents, "WAIT", 0), (incidents, "STEADY", 0)):
        monkeypatch.setattr(module, name, value)
    monkeypatch.setattr("app.engine.checker.THINK_EVERY", 0.1)
    db.put_setting(conn, "alert_quiet", "0")
    vault = Vault(config.key_path)
    alerts.save(conn, vault, "ntfy", {"url": f"http://127.0.0.1:{phone.server_address[1]}/topic", "token": ""})
    outside.save(conn, vault, f"{demo.url}alive")
    slug = projects.create(config.project_dir, "Demo", {}, projects.clean_check({"id": "web", "type": "web", "url": demo.url}), set())
    projects.sync(conn, config.project_dir, int(time.time()))
    project = conn.execute("SELECT id FROM projects WHERE slug = ?", (slug,)).fetchone()[0]
    projects.approve(conn, project, 1, "web")
    check = conn.execute("SELECT id FROM checks").fetchone()[0]

    def start():
        checker = Checker(lambda: db.connect(config.db_path), config.project_dir, vault=vault)
        checker.start()
        return checker
    checker = start()
    try:
        wait_for(lambda: db.setting(conn, "outside_ok_at", "0") != "0")
        demo.mode = "error"
        checker.look_again([check])
        wait_for(lambda: got == ["Demo is down"])
        checker.stop()
        checker = start()
        time.sleep(1)
        assert got == ["Demo is down"]
        demo.mode = "ok"
        checker.look_again([check])
        wait_for(lambda: got == ["Demo is down", "Demo works again"])
    finally:
        checker.stop()
        phone.shutdown()
        phone.server_close()


def test_every_key_in_the_pages_exists():
    keys = set()
    for path in (*(ROOT / "app/web").glob("*.py"), *(ROOT / "app/web/templates").glob("*.html"), ROOT / "app/alerts.py"):
        keys |= {(path.name, k) for k in re.findall(r"""\bt\(\s*['"]([a-z0-9_.]+[a-z0-9_])['"]\s*[,)]""", path.read_text())}
    assert len(keys) > 200 and not [k for k in keys if not text.has(k[1])]
    for kind in ("failed", "recovered", "left", "ended", "unstable", "cause", "told", "told_maybe"):
        assert text.has(f"line.{kind}")
    for problem in ("offline", "wrong_link", "answer", "unreadable"):
        assert text.has(f"outside.error.{problem}")
