"""Finding new versions, asking the helper, and telling how it went."""
import json
import re
import socket
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.config as settings
from app import db, updates
from app.web import text
from app.web.app import create_app
from tests.conftest import ORIGIN, PASSWORD, wait_for

ROOT = Path(__file__).parent.parent


def release(version, **more):
    return {"tag_name": f"v{version}", "draft": False, "prerelease": "-" in version, "body": f"- Notes of {version}", **more}


def test_order_of_versions():
    right = ["0.1.0", "0.2.0-beta.1", "0.2.0-rc.1", "0.2.0-rc.2", "0.2.0-rc.10", "0.2.0", "0.10.0", "1.0.0"]
    assert sorted(reversed(right), key=updates.order) == right


def test_newest():
    found = [release("0.9.0"), release("0.10.0"), release("0.11.0", draft=True), release("0.12.0-rc.1"), release("nonsense"), {}, 5, None]
    assert updates.newest(found, False).version == "0.10.0" and updates.newest(found, True).version == "0.12.0-rc.1"
    assert updates.newest([], True) is None


@pytest.mark.parametrize("reply, status, problem", [
    ([release("99.0.0")], 200, ""), ([], 200, "nothing_published"), ("x", 404, "nothing_published"), ("x", 403, "too_often"),
    ("x", 500, "github"), ("not json", 200, "github"), ({"a": 1}, 200, "nothing_published"), ("x" * 2_000_000, 200, "github")])
def test_look(conn, reply, status, problem):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class GitHub(BaseHTTPRequestHandler):
        def do_GET(self):
            assert settings.REPO in self.path
            self.send_response(status)
            self.end_headers()
            try:
                self.wfile.write((reply if isinstance(reply, str) else json.dumps(reply)).encode())
            except ConnectionError:
                pass

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), GitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        updates.look(conn, 1000, f"http://127.0.0.1:{server.server_port}")
    finally:
        server.shutdown()
        server.server_close()
    assert db.setting(conn, "update_problem") == problem and db.setting(conn, "update_checked_at") == "1000"
    assert (updates.available(conn) is not None) == (problem == "")


def test_no_internet_keeps_what_was_known(conn, closed_port):
    db.put_setting(conn, "update_newest", json.dumps({"version": "99.0.0", "notes": ""}))
    updates.look(conn, 1000, f"http://127.0.0.1:{closed_port}")
    assert db.setting(conn, "update_problem") == "unreachable" and updates.available(conn).version == "99.0.0"


@pytest.fixture
def helper(config, tmp_path):
    """Stands in for the root helper: remembers what it was told."""
    config = replace(config, update_dir=tmp_path / "helper", update_socket=tmp_path / "door")
    config.update_dir.mkdir()
    heard, door = [], socket.socket(socket.AF_UNIX)
    door.bind(str(config.update_socket))
    door.listen()

    def listen():
        try:
            while True:
                with door.accept()[0] as visitor:
                    heard.append(visitor.recv(100))
        except OSError:
            pass

    threading.Thread(target=listen, daemon=True).start()
    yield config, heard
    door.close()


def tell(config, phase, problem="", started=None, at=None):
    now = int(time.time())
    (config.update_dir / "state.json").write_text(json.dumps(
        {"phase": phase, "from": "0.2.0", "to": "99.0.0", "started": started or now, "at": at or now, "problem": problem}))


@pytest.fixture
def owner(helper):
    config, _ = helper
    with TestClient(create_app(config), client=("192.168.1.20", 5000), headers=ORIGIN) as client:
        client.post("/start", data={"code": config.setup_code_path.read_text(), "name": "sam", "password": PASSWORD, "again": PASSWORD})
        db.put_setting(db.connect(config.db_path), "update_newest", json.dumps({"version": "99.0.0", "notes": "### New\n- <b>Bold</b> thing\n- Other"}))
        yield client


def test_update_from_the_browser(owner, helper):
    config, heard = helper
    assert "New version" in owner.get("/").text
    page = owner.get("/about").text
    assert "Version 99.0.0 is available" in page and "&lt;b&gt;Bold&lt;/b&gt; thing" in page and "<b>Bold" not in page
    assert owner.post("/about/update", follow_redirects=False).headers["location"] == "/about/updating"
    wait_for(lambda: heard == [b"stable\n"])
    assert owner.get("/about/progress").json()["busy"]  # before the helper says anything
    tell(config, "installing")
    assert "installing version 99.0.0" in owner.get("/about/progress").json()["words"]
    owner.post("/about/update")
    time.sleep(0.1)
    assert len(heard) == 1  # one at a time
    tell(config, "undone", "start")
    assert not owner.get("/about/progress").json()["busy"]
    assert "0.2.0 is back, with your data as it was. It didn&#39;t start properly." in owner.get("/about").text
    owner.post("/about/options", data={"update_test": "on"})
    db.put_setting(db.connect(config.db_path), "update_newest", json.dumps({"version": "99.0.0", "notes": ""}))
    owner.post("/about/update")
    wait_for(lambda: heard == [b"stable\n", b"test\n"])


def test_silent_or_missing_helper(owner, helper):
    config, _ = helper
    conn = db.connect(config.db_path)
    db.put_setting(conn, "update_asked_at", int(time.time()) - 60)
    assert "stopped answering" in owner.get("/about/progress").json()["words"]
    tell(config, "installing", at=int(time.time()) - 5000)
    assert not owner.get("/about/progress").json()["busy"]
    (config.update_dir / "state.json").write_text('{"phase": "<script>"')
    assert owner.get("/about").status_code == 200
    config.update_socket.unlink()
    reply = owner.post("/about/update")
    assert reply.status_code == 503 and "sudo lanternkeep-update" in reply.text


def test_nightly_update_is_off_and_tries_a_version_once(conn, helper):
    config, heard = helper
    db.put_setting(conn, "update_newest", json.dumps({"version": "99.0.0", "notes": ""}))
    now = int(time.time())
    db.put_setting(conn, "update_checked_at", now)
    updates.every_hour(config, conn, now, 4)
    assert not heard
    db.put_setting(conn, "update_auto", "1")
    updates.every_hour(config, conn, now, 5)
    assert not heard
    for _ in range(3):
        updates.every_hour(config, conn, now, 4)
    wait_for(lambda: heard)
    time.sleep(0.1)
    assert heard == [b"stable\n"]


def test_no_daily_look_when_turned_off(conn, config, monkeypatch):
    looks = []
    monkeypatch.setattr(updates, "look", lambda *_: looks.append(1))
    updates.every_hour(config, conn, 10**9, 12)
    db.put_setting(conn, "update_look", "0")
    updates.every_hour(config, conn, 10**9, 12)
    assert looks == [1]


def test_every_ending_has_words():
    script = (ROOT / "packaging/install.sh").read_text()
    for problem in re.findall(r"(?:stop_with|go_back) ([a-z_]+) ", script) + ["undo", "power", "start"]:
        assert text.has(f"update.why.{problem}"), problem
    for phase in (*updates.PHASES, "silent"):
        assert text.has(f"update.phase.{phase}")


def test_the_same_names_everywhere():
    """The few things that have to be written twice."""
    script, common = (ROOT / "packaging/install.sh").read_text(), (ROOT / "scripts/common.sh").read_text()
    name = settings.PRODUCT_NAME.lower()
    assert f"\nAPP={name}\n" in script and f"\nAPP={name}\n" in common and f"\nREPO={settings.REPO} " in script
    assert f"\nDEFAULT_PORT={settings.DEFAULT_PORT} " in common
    assert f"## [{settings.VERSION}]" in (ROOT / "CHANGELOG.md").read_text() and updates.notes_of(settings.VERSION)
    assert f'version = "{settings.VERSION}"' in (ROOT / "pyproject.toml").read_text()


def test_all_words_come_from_the_translation_file():
    for path in (ROOT / "app/web/templates").glob("*.html"):
        plain = re.sub(r"<(pre|code)\b.*?</\1>", " ", path.read_text(), flags=re.S)  # commands are the same in every language
        source = re.sub(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", " ", plain, flags=re.S)
        attributes = re.findall(r'(?:title|alt|placeholder|aria-label)="([^"]*)"', source)
        words = re.findall(r"[A-Za-z]{2,}", re.sub(r"<[^>]*>", " ", source) + " ".join(attributes))
        assert set(words) <= {"MB"}, f"{path.name}: {words}"
