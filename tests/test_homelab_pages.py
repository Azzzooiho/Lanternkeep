"""The Homelab page, connecting Proxmox, speed tests, links and charts."""
import re
import time

import pytest

from app import db
from app.checks import proxmox
from app.engine import history
from app.engine.checker import Checker
from app.vault import Vault
from tests import fakes
from tests.conftest import wait_for


@pytest.fixture
def pve(tmp_path):
    fake = fakes.Proxmox(tmp_path)
    proxmox.CHECK._hosts.clear()
    yield fake
    fake.stop()


@pytest.fixture
def conn(signed_in, config):
    c = db.connect(config.db_path)
    yield c
    c.close()


def connect(client, pve, **more):
    page = client.post("/homelab/proxmox", data={"url": pve.url}).text
    mark = re.search(r'name="fingerprint" value="([^"]+)"', page)[1]
    return client.post("/homelab/proxmox/token", data={"url": pve.url, "fingerprint": mark, "same": "on", "token": fakes.TOKEN, **more})


def test_the_homelab_page_needs_an_account(browser):
    for path in ("/homelab", "/homelab/live", "/homelab/proxmox", "/homelab/speed"):
        assert "/homelab" not in str(browser.get(path).url)


def test_connecting_proxmox(signed_in, conn, pve, config):
    assert not pve.asked
    page = signed_in.post("/homelab/proxmox", data={"url": pve.url}).text
    assert "Make sure it" in page and not pve.asked  # the certificate is looked at, but nothing was asked yet
    assert "Compare the two fingerprints first" in connect(signed_in, pve, same="").text and not pve.asked
    pve.rights["/"]["Sys.PowerMgmt"] = 1
    page = connect(signed_in, pve).text
    assert "can change things" in page and fakes.TOKEN not in page and not conn.execute("SELECT 1 FROM projects").fetchone()
    del pve.rights["/"]["Sys.PowerMgmt"]
    assert connect(signed_in, pve, backups="2d").url.path == "/homelab"
    assert fakes.TOKEN.encode() not in config.db_path.read_bytes() and not any(fakes.TOKEN in f.read_text() for f in config.project_dir.glob("*.toml"))
    checker = Checker(lambda: db.connect(config.db_path), config.project_dir, vault=Vault(config.key_path))
    checker.start()
    try:
        wait_for(lambda: conn.execute("SELECT 1 FROM reports").fetchone())
    finally:
        checker.stop()
    page = signed_in.get("/homelab").text
    for words in ("debian-apps (101)", "Processor 12%, memory 5.1 of 8.6 GB", "Switched off. It isn", "Storage local-lvm"):
        assert words in page
    assert ">Off</span>" in page and "Proxmox" in signed_in.get("/").text
    edit = signed_in.get("/projects/proxmox/checks/proxmox").text
    assert "There is a token" in edit and fakes.TOKEN not in edit
    assert "debian-apps: processor" in signed_in.get("/projects/proxmox/checks/proxmox/charts").text


@pytest.mark.parametrize("typed, words", [("http://pve.lan:8006", "must start with https"), ("", "Fill in this field"), ("127.0.0.1:1", "Nothing answers at 127.0.0.1:1"), ("https://a:b@pve.lan", "password")])
def test_a_wrong_proxmox_address(signed_in, typed, words):
    reply = signed_in.post("/homelab/proxmox", data={"url": typed})
    assert reply.status_code in (400, 422) and words in reply.text


def test_something_without_https_is_not_proxmox(signed_in, demo):
    assert "not with https" in signed_in.post("/homelab/proxmox", data={"url": demo.url.replace("http://", "https://")}).text


def test_watching_this_server_and_the_internet(signed_in, conn):
    for what in ("machine", "internet", "machine"):
        assert signed_in.post("/homelab/watch", data={"what": what}).url.path == "/homelab"
    assert [r[0] for r in conn.execute("SELECT type FROM checks ORDER BY id")] == ["machine", "internet"]
    assert signed_in.post("/homelab/watch", data={"what": "proxmox"}).status_code == 404
    assert "Runs a speed test" not in signed_in.get("/homelab").text and "Turned off, because every test uses data" in signed_in.get("/homelab").text


def test_speed_tests_show_their_cost_first(signed_in, conn):
    signed_in.post("/homelab/watch", data={"what": "internet"})
    page = signed_in.get("/homelab/speed").text
    assert "Every 1 day: about 0.8 GB a month" in page and "Every 6 hours: about 3 GB a month" in page
    assert not conn.execute("SELECT 1 FROM checks WHERE type = 'speed'").fetchone()
    assert signed_in.post("/homelab/speed", data={"every": "20s"}).status_code == 404
    signed_in.post("/homelab/speed", data={"every": "7d"})
    assert conn.execute("SELECT every FROM checks WHERE type = 'speed'").fetchone()[0] == 7 * 86400
    assert "Uses about 0.1 GB a month" in signed_in.get("/homelab").text


def test_confirming_links(signed_in, conn, demo):
    signed_in.post("/homelab/watch", data={"what": "machine"})
    for name in ("Magpie", "Other"):
        signed_in.post("/projects/new", data={"type": "web", "name": name, "url": demo.url, "every": "1m"})
    assert "Magpie runs on This server" in signed_in.get("/homelab").text
    signed_in.post("/homelab/links", data={"link": ["magpie this-server", "other made-up"]})
    assert [tuple(r) for r in conn.execute("SELECT needs FROM dependencies")] == [("this-server",)]
    assert "belong together" not in signed_in.get("/homelab").text


def test_the_internet_check_waits_for_approval_of_both_addresses(signed_in, conn, config):
    (config.project_dir / "net.toml").write_text('name = "Net"\n[[checks]]\nid = "it"\ntype = "internet"\nfirst = "192.0.2.1"\nsecond = "192.0.2.2"\n')
    from app import projects
    projects.sync(conn, config.project_dir, int(time.time()))
    conn.execute("INSERT OR REPLACE INTO check_state (check_id, status, message, last_run, since) SELECT id, 'unknown', 'check.not_approved', ?, ? FROM checks", (int(time.time()),) * 2)
    page = signed_in.get("/projects/net").text
    assert "Allow contact with 192.0.2.1, 192.0.2.2" in page
    signed_in.post("/projects/net/checks/it/approve", data={"address": "192.0.2.1"})
    assert not conn.execute("SELECT 1 FROM approved_addresses").fetchone()
    signed_in.post("/projects/net/checks/it/approve", data={"address": "192.0.2.1, 192.0.2.2"})
    assert conn.execute("SELECT count(*) FROM approved_addresses").fetchone()[0] == 2


def test_old_saved_messages_still_show(signed_in, conn, demo):
    signed_in.post("/projects/new", data={"type": "web", "name": "Old", "url": demo.url, "every": "1m"})
    conn.execute("INSERT INTO status_changes (check_id, at, status, message, args) VALUES (1, ?, 'unknown', 'check.not_approved', ?)", (int(time.time()), '{"host": "a", "port": 1}'))
    assert "allowed yet" in signed_in.get("/projects/old").text


def test_charts_of_an_ordinary_check(signed_in, conn, demo):
    signed_in.post("/projects/new", data={"type": "web", "name": "Demo", "url": demo.url, "every": "1m"})
    now = int(time.time())
    assert "no measurements for this period" in signed_in.get("/projects/demo/checks/web-page/charts").text
    for at in range(now - 7200, now, 60):
        history.record(conn, 1, at, {"response": (20, "ms")})
    for days in (1, 7, 30, 365, 99):
        reply = signed_in.get(f"/projects/demo/checks/web-page/charts?days={days}")
        assert reply.status_code == 200
    page = signed_in.get("/projects/demo/checks/web-page/charts").text
    assert "Time to answer: between 20 ms and 20 ms, now 20 ms." in page and "<table>" in page
    assert signed_in.get("/projects/demo/checks/nothing/charts").status_code == 404


def test_the_power_log(signed_in, conn):
    now = int(time.time())
    assert "Nothing recorded yet" in signed_in.get("/homelab").text
    conn.execute("INSERT INTO power_events (started_at, ended_at, back_at, kind, source, host_known) VALUES (?, ?, ?, 'cut', 'estimate', 1)", (now - 7300, now - 100, now - 90))
    page = signed_in.get("/homelab").text
    assert "Power cut or crash of the host" in page and "(estimate)" in page and "lasted 2 hours" in page
    assert "cut off in the last day" not in signed_in.get("/").text  # nothing is watched yet, so home only shows how to start


def test_checking_the_connection(signed_in):
    page = signed_in.post("/settings/connection").text
    assert "Access from the internet is always refused" in page
