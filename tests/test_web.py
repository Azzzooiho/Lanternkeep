import re
import time

import pytest
from fastapi.testclient import TestClient

from app import db, projects
from app.web.app import create_app
from tests.conftest import ORIGIN, PASSWORD, wait_for

NEW = {"type": "web", "name": "Magpie", "url": "http://127.0.0.1:9/", "text": "", "affects": "New deals won't arrive.", "every": "1m",
       "slow_ms": "3000", "timeout": "10", "codes": "200-399"}


def add(client, **changes):
    reply = client.post("/projects/new", data={**NEW, **changes}, follow_redirects=False)
    assert reply.status_code == 303, reply.text
    return reply.headers["location"]


def test_everything_needs_a_login(browser):
    assert browser.get("/", follow_redirects=False).headers["location"] == "/login"
    for path in ("/list", "/projects/new", "/settings", "/archive", "/projects/x"):
        assert browser.get(path, follow_redirects=False).status_code == 303
    assert browser.post("/projects/new", data=NEW, follow_redirects=False).status_code == 303
    assert browser.get("/alive").text == "ok"


def test_account_and_login(signed_in):
    assert "Nothing is being watched yet" in signed_in.get("/").text
    signed_in.post("/logout")
    assert signed_in.get("/start", follow_redirects=False).headers["location"] == "/login"
    for _ in range(5):
        assert signed_in.post("/login", data={"name": "sam", "password": "wrong"}).status_code == 401
    assert signed_in.post("/login", data={"name": "sam", "password": PASSWORD}).status_code == 429


def test_password_change_signs_out_others(signed_in, config):
    old = signed_in.cookies["tower_session"]
    assert signed_in.post("/settings/password", data={"current": "no", "password": "x" * 12, "again": "x" * 12}).status_code == 400
    assert "was changed" in signed_in.post("/settings/password", data={"current": PASSWORD, "password": "x" * 12, "again": "x" * 12}).text
    signed_in.cookies.clear()
    signed_in.cookies.set("tower_session", old)
    assert signed_in.get("/", follow_redirects=False).status_code == 303


def test_strangers_are_refused(config):
    app = create_app(config)
    with TestClient(app, client=("8.8.8.8", 1)) as outside:
        assert outside.get("/alive").status_code == 403
    with TestClient(app, client=("192.168.1.2", 1)) as inside:
        assert inside.post("/login", data={"name": "a", "password": "b"}).status_code == 403
        assert inside.post("/login", data={"name": "a", "password": "b"}, headers={"Origin": "http://evil.example"}).status_code == 403
        assert inside.post("/login", content=b"x" * 70000, headers=ORIGIN).status_code == 413


def test_project_from_start_to_archive(signed_in, config):
    where = add(signed_in)
    assert where == "/projects/magpie"
    assert (config.project_dir / "magpie.toml").stat().st_mode & 0o777 == 0o600
    page = signed_in.get(where).text
    assert "Waiting for the first result" in page and "New deals won&#39;t arrive." in page and "http://127.0.0.1:9/" in page
    assert add(signed_in) == "/projects/magpie-2"
    form = signed_in.get(where + "/checks/web-page").text
    seen = re.search(r'name="seen" value="(\w+)"', form)[1]
    reply = signed_in.post(where + "/checks/web-page", data={**NEW, "seen": seen, "label": "Front <b>page</b>"})
    assert "Front &lt;b&gt;page&lt;/b&gt;" in reply.text and "<b>page" not in reply.text
    assert signed_in.post(where + "/checks/new", data={"type": "heartbeat", "label": "Backup", "period": "1d", "grace": "1h"}).status_code == 200
    assert "Paused" in signed_in.post(where + "/state", data={"state": "paused"}).text
    signed_in.post(where + "/state", data={"state": "archived"})
    assert "magpie-2" in signed_in.get("/").text and '"/projects/magpie"' not in signed_in.get("/").text
    assert "Magpie" in signed_in.get("/archive").text
    signed_in.post(where + "/state", data={"state": "active"})
    assert '"/projects/magpie"' in signed_in.get("/").text
    signed_in.post(where + "/checks/backup/remove")
    assert "Backup" not in signed_in.get(where + "/live").text.split("What changed")[0]


@pytest.mark.parametrize("field, value, words", [("name", "", "Fill in"), ("url", "magpie.lan", "complete address"), ("every", "1s", "between"), ("timeout", "x", "whole number")])
def test_form_mistakes_keep_what_was_typed(signed_in, field, value, words):
    reply = signed_in.post("/projects/new", data={**NEW, field: value})
    assert reply.status_code == 400 and words in reply.text and "New deals won&#39;t arrive." in reply.text and 'aria-invalid="true"' in reply.text


def test_file_changed_while_the_form_was_open(signed_in, config):
    where = add(signed_in)
    seen = re.search(r'name="seen" value="(\w+)"', signed_in.get(where + "/edit").text)[1]
    path = config.project_dir / "magpie.toml"
    path.write_text(path.read_text() + "# written by hand\n")
    form = {"name": "Mine", "description": "", "link": "", "group": "", "seen": seen}
    reply = signed_in.post(where + "/edit", data=form)
    assert reply.status_code == 409 and "written by hand" in reply.text and 'value="Mine"' in reply.text
    form["seen"] = re.search(r'name="seen" value="(\w+)"', reply.text)[1]
    assert signed_in.post(where + "/edit", data=form).status_code == 200
    assert "Mine" in path.read_text() and "written by hand" in path.read_text()


def test_broken_file_is_explained_and_protected(signed_in, config):
    where = add(signed_in)
    path = config.project_dir / "magpie.toml"
    path.write_text("name = ")
    reply = signed_in.post(where + "/state", data={"state": "paused"})
    assert reply.status_code == 409 and "Line 1" in reply.text and path.read_text() == "name = "
    assert "has a mistake" in signed_in.get("/").text and "last version that worked" in signed_in.get(where).text
    (config.project_dir / "My App.toml").write_text("")
    assert "My App.toml" in signed_in.get("/").text


def test_deleted_file_can_come_back(signed_in, config):
    where = add(signed_in)
    (config.project_dir / "magpie.toml").unlink()
    assert signed_in.post(where + "/state", data={"state": "paused"}).status_code in (200, 409)
    signed_in.post(where + "/state", data={"state": "active"})
    assert (config.project_dir / "magpie.toml").exists()


def heartbeat(signed_in):
    reply = signed_in.post("/projects/new", data={"type": "heartbeat", "name": "Backup", "period": "1d", "grace": "1h"})
    assert "no private link yet" in signed_in.get("/projects/backup").text or reply.status_code == 200
    page = signed_in.post("/projects/backup/checks/regular-sign-of-life/link").text
    return re.search(r'value="http://testserver(/push/[\w-]+)"', page)[1]


def test_private_links(signed_in, config):
    link = heartbeat(signed_in)
    assert link not in signed_in.get("/projects/backup").text  # shown only once
    with TestClient(signed_in.app, client=("192.168.1.9", 1)) as script:  # no login, no Origin
        assert script.post(link).text == "thanks\n" and script.get(link + "?status=down").status_code == 200
        assert script.post(link + "?status=great").status_code == 422 and script.post("/push/nope").status_code == 404
        newer = heartbeat_again(signed_in)
        assert script.post(link).status_code == 404 and script.post(newer).status_code == 200
    raw = b"".join(p.read_bytes() for p in config.data_dir.rglob("*") if p.is_file())
    assert link.split("/")[-1].encode() not in raw


def heartbeat_again(client):
    page = client.post("/projects/backup/checks/regular-sign-of-life/link").text
    assert "It has no private link yet" not in page
    return re.search(r'value="http://testserver(/push/[\w-]+)"', page)[1]


def test_only_the_shown_address_is_approved(signed_in, config):
    where = add(signed_in)
    path = config.project_dir / "magpie.toml"
    path.write_text(path.read_text().replace("127.0.0.1:9", "127.0.0.1:22"))
    conn = db.connect(config.db_path)
    projects.sync(conn, config.project_dir, int(time.time()))
    signed_in.post(where + "/checks/web-page/approve", data={"address": "127.0.0.1:9"})
    assert not projects.is_approved(conn, 1, ("127.0.0.1", 22))
    signed_in.post(where + "/checks/web-page/approve", data={"address": "127.0.0.1:22"})
    assert projects.is_approved(conn, 1, ("127.0.0.1", 22))
    conn.close()


def test_safety_headers(signed_in):
    reply = signed_in.get("/")
    assert "default-src 'none'" in reply.headers["content-security-policy"] and reply.headers["cache-control"] == "no-store"
    assert "style=" not in reply.text and signed_in.get("/nope").status_code == 404
