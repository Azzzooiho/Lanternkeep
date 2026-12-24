"""Messages: when they go out, what is in them, and that nothing is told twice."""
import asyncio
import json
import time

import pytest

from app import alerts, db
from app.channels import base, channels
from app.channels.base import Channel, Message, NotSent
from app.checks.base import BadSetting
from app.vault import Vault
from tests.test_incidents import T, World


class Fake(Channel):
    name = "fake"

    def __init__(self):
        self.sent, self.problem = [], None

    async def send(self, config, message):
        if self.problem:
            raise self.problem
        self.sent.append(message)


@pytest.fixture
def vault(tmp_path):
    return Vault(tmp_path / "key")


@pytest.fixture
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def world(conn, vault, utc, monkeypatch):
    world, fake = World(conn), Fake()
    world.now = T - T % 86400 + 12 * 3600  # noon, far from the quiet hours
    monkeypatch.setattr(alerts, "channels", lambda: {"fake": fake})
    alerts.save(conn, vault, "fake", {})
    world.fake, world.sent, plain = fake, fake.sent, world.look

    def look():
        plain()
        alerts.daily(conn, world.now)
        for name in alerts.waiting(conn, world.now):
            asyncio.run(alerts.send_due(conn, vault, name, lambda: world.now))
    world.look = look
    return world


def titles(world):
    return [m.title for m in world.sent]


def test_one_message_at_the_start_and_one_at_the_end(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    assert not world.sent  # related failures get a moment to join
    world.wait(3600)
    assert titles(world) == ["Magpie is down"]
    world.set("ok", "Magpie")
    world.wait(600)
    assert titles(world) == ["Magpie is down", "Magpie works again"] and "It lasted 1 hour" in world.sent[1].lines[0]
    assert "told" in world.kinds(1)


def test_a_blip_is_not_worth_a_message(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    world.wait(40)
    world.set("ok", "Magpie")
    world.wait(1200)
    assert not world.sent and world.all()[0]["ended_at"]


def test_a_storm_is_one_message(world):
    world.project("Host")
    for n in range(29):
        world.project(f"App{n}", needs=["Host"])
    world.set("down", *[n for n in world.ids if n != "Host"])
    world.now += 20
    world.set("down", "Host")
    world.wait(900)
    assert titles(world) == ["Host is down"] and "and 25 more" in "\n".join(world.sent[0].lines)
    world.set("ok", *world.ids)
    world.wait(900)
    assert titles(world) == ["Host is down", "Host works again"]


def test_unrelated_problems_at_once_are_one_message_too(world):
    for n in range(30):
        world.project(f"App{n}")
    world.set("down", *world.ids)
    world.wait(300)
    assert titles(world) == ["30 problems"] and len(world.sent[0].lines) == alerts.MOST + 1


def test_flapping_does_not_keep_sending(world):
    world.project("Magpie")
    for _ in range(60):  # five hours
        world.set("down", "Magpie")
        world.wait(90)
        world.set("ok", "Magpie")
        world.wait(210)
    assert len(world.sent) <= 7


def test_nothing_is_repeated_after_a_restart(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    world.wait(120)
    alerts.after_start(world.conn, None, world.now)
    world.wait(600)
    assert len(world.sent) == 1


def test_a_message_that_was_on_its_way_is_not_sent_again(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    world.conn.execute("UPDATE deliveries SET state = 'sending'")  # the app stopped right here
    alerts.after_start(world.conn, None, world.now)
    world.wait(600)
    assert not world.sent
    world.set("ok", "Magpie")
    world.wait(300)
    assert titles(world) == ["Magpie works again"]


def test_an_unclear_ending_is_not_sent_again_and_is_shown(world):
    world.project("Magpie")
    world.fake.problem = NotSent("unsure", unsure=True)
    world.set("down", "Magpie")
    world.wait(120)
    world.fake.problem = None
    world.wait(3600)
    assert not world.sent and "told_maybe" in world.kinds(1)
    assert world.conn.execute("SELECT error FROM channels").fetchone()[0] == "unsure"


def test_no_internet_means_one_summary_afterwards(world):
    for name in ("Magpie", "Router", "Shop"):
        world.project(name)
    world.fake.problem = NotSent("offline")
    world.set("down", "Router")
    world.wait(900)
    world.set("down", "Magpie", "Shop")
    world.wait(900)
    world.set("ok", "Router", "Shop")
    world.wait(900)
    assert not world.sent
    world.fake.problem = None
    world.wait(900)
    [m] = world.sent
    words = "\n".join(m.lines)
    assert m.title == "3 problems" and "This comes late" in words and "Router: Web: Nothing answers at its address. It lasted 30 minutes" in words
    assert "Magpie: Web: Nothing answers at its address. Since" in words
    assert tuple(world.conn.execute("SELECT failing_since, tries, error FROM channels").fetchone()) == (None, 0, "")


def test_it_waits_longer_after_each_failure(world):
    world.project("Magpie")
    world.fake.problem = NotSent("offline")
    tries = []
    original = world.fake.send

    async def count(config, message):
        tries.append(world.now)
        await original(config, message)
    world.fake.send = count
    world.set("down", "Magpie")
    world.wait(3600)
    assert 6 <= len(tries) <= 12
    world.fake.problem = NotSent("refused", lasting=True)
    tries.clear()
    world.wait(3 * 3600, 60)
    assert len(tries) <= 4


def test_quiet_hours(world):
    db.put_setting(world.conn, "alert_break", "0")
    world.project("Magpie")
    world.now += 11 * 3600  # 23:00
    world.set("down", "Magpie")
    world.wait(8 * 3600, 300)
    assert not world.sent
    world.wait(2 * 3600, 300)
    assert titles(world) == ["Magpie is down"]


def test_urgent_ones_may_break_quiet_hours(world):
    world.project("Magpie")
    world.now += 11 * 3600
    world.set("down", "Magpie")
    world.wait(120)
    assert titles(world) == ["Magpie is down"]


@pytest.mark.parametrize("start, end, at, quiet", [("22:00", "08:00", 23, True), ("22:00", "08:00", 7, True), ("22:00", "08:00", 8, False), ("22:00", "08:00", 21, False),
                                                  ("13:00", "14:00", 13, True), ("13:00", "14:00", 14, False), ("08:00", "08:00", 8, False)])
def test_when_it_is_quiet(conn, utc, start, end, at, quiet):
    db.put_setting(conn, "alert_quiet_from", start)
    db.put_setting(conn, "alert_quiet_to", end)
    assert alerts.is_quiet(conn, T - T % 86400 + at * 3600) is quiet


def test_small_problems_come_once_a_day(world):
    world.project("Magpie")
    world.project("Shop")
    world.look()
    world.set("degraded", "Magpie", "Shop")
    world.wait(7200, 60)
    world.set("ok", "Shop")
    assert not world.sent
    world.wait(86400, 600)
    [m] = world.sent
    assert m.title == "2 minor problems" and m.quiet and "solved after 2 hours" in "\n".join(m.lines) and "not solved yet" in "\n".join(m.lines)
    assert time.gmtime(world.conn.execute("SELECT sent_at FROM channels").fetchone()[0]).tm_hour == 9
    world.wait(3 * 86400, 1800)  # no news, no message
    assert len(world.sent) == 1


def test_maintenance_is_silent(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    world.conn.execute("INSERT INTO maintenance (project_id, started_at, ends_at, who) VALUES (1, ?, ?, 'sam')", (world.now, world.now + 3600))
    world.wait(1800)
    assert not world.sent
    world.wait(2000)
    assert titles(world) == ["Magpie is down"]


def test_switched_off_means_silent(world):
    world.project("Magpie", alerts="off")
    world.set("down", "Magpie")
    world.wait(2 * 86400, 1800)
    assert not world.sent and world.open()


def test_a_channel_added_later_hears_what_is_wrong_now(world, vault):
    alerts.remove(world.conn, "fake")
    world.project("Magpie")
    world.set("down", "Magpie")
    world.wait(3600)
    alerts.save(world.conn, vault, "fake", {})
    world.wait(120)
    assert titles(world) == ["Magpie is down"]


def test_nothing_private_goes_out(world):
    world.project("Magpie 10.0.0.7")
    world.set("down", "Magpie 10.0.0.7", message="contract.said")
    world.conn.execute("UPDATE check_state SET args = ?", (json.dumps({"text": "http://magpie.lan/x?key=abc and 192.168.1.9:8080 fail", "try": "see https://secret.example/a"}),))
    world.conn.execute("DELETE FROM incidents")
    world.look()
    world.wait(300)
    world.set("unknown", "Magpie 10.0.0.7", message="web.no_name")
    everything = "\n".join(m.title + "\n" + "\n".join(m.lines) for m in world.sent)
    assert world.sent and not [x for x in ("magpie.lan", "abc", "192.168", "10.0.0.7", "secret.example") if x in everything]


def test_no_words_with_an_address_in_a_message(world):
    """Every message that names a host has a version without it."""
    from app.web import text
    for key, words in text._words("en").items():
        if key.split(".")[0] in ("web", "contract", "heartbeat", "check") and "{host}" in words and key != "check.not_approved":
            assert text.has(f"{key}.alert") and "{host}" not in text._words("en")[f"{key}.alert"], key


def test_a_mistake_in_the_wording_still_sends_something(world, monkeypatch):
    monkeypatch.setattr(alerts, "compose", lambda *_: 1 / 0)
    world.project("Magpie")
    world.set("down", "Magpie")
    world.wait(120)
    assert titles(world) == ["1 problem"]


def test_a_lost_key_is_told_and_harmless(world, tmp_path, monkeypatch):
    world.project("Magpie")
    world.conn.execute("UPDATE channels SET sealed = ?", (Vault(tmp_path / "other").seal("{}", "channel:fake"),))
    world.set("down", "Magpie")
    world.wait(120)
    assert world.conn.execute("SELECT error FROM channels").fetchone()[0] == "unreadable"


def test_a_lost_key_is_noticed_at_the_start(world, tmp_path):
    alerts.after_start(world.conn, Vault(tmp_path / "other"), world.now)
    assert tuple(world.conn.execute("SELECT error, failing_since FROM channels").fetchone()) == ("unreadable", world.now)


# --- the real channels, against a real web server ---------------------------------------------------


@pytest.fixture
def server():
    """Answers each POST the way the test wants."""
    import http.server
    import threading
    got, how = [], {"code": 200, "headers": {}, "hang": False}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            got.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            if how["hang"]:
                self.connection.close()
                return
            self.send_response(how["code"])
            for k, v in how["headers"].items():
                self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    s.got, s.how, s.url = got, how, f"http://127.0.0.1:{s.server_address[1]}"
    yield s
    s.shutdown()
    s.server_close()


def test_ntfy(server):
    way = channels()["ntfy"]
    config = way.clean({"url": f"{server.url}/my-topic/", "token": "tk_abc"})
    asyncio.run(way.send(config, Message("Magpie is down", ("Line é 1", "Line 2"), "down")))
    [(path, headers, body)] = server.got
    assert path == "/" and headers["Authorization"] == "Bearer tk_abc"
    assert body == {"topic": "my-topic", "title": "Magpie is down", "message": "Line é 1\nLine 2", "priority": 4}
    asyncio.run(way.send(config, Message("x", tuple("é" * 200 for _ in range(100)))))
    assert len(server.got[1][2]["message"].encode()) < 4096


def test_discord(server, monkeypatch):
    from app.channels import discord
    seen = []

    async def post(url, body, headers=None):
        seen.append((url, body))
    monkeypatch.setattr(discord, "post", post)
    way = channels()["discord"]
    config = way.clean({"url": "https://discordapp.com/api/webhooks/123/ab-C_d/"})
    asyncio.run(way.send(config, Message("@everyone **bold**", ("[x](http://y)",), "down", quiet=True)))
    [(url, body)] = seen
    assert url == "https://discord.com/api/webhooks/123/ab-C_d?wait=true" and body["allowed_mentions"] == {"parse": []} and body["flags"] == 4096
    assert "**bold" not in body["embeds"][0]["title"] and "[x](" not in body["embeds"][0]["description"]


@pytest.mark.parametrize("url", ["", "http://discord.com/api/webhooks/1/a", "https://discord.com.evil.example/api/webhooks/1/a", "https://discord.com/api/users/1",
                                 "https://discord.com:8443/api/webhooks/1/a", "https://u:p@discord.com/api/webhooks/1/a"])
def test_only_real_webhooks(url):
    with pytest.raises(BadSetting):
        channels()["discord"].clean({"url": url})


@pytest.mark.parametrize("url", ["https://ntfy.sh", "https://ntfy.sh/", "https://ntfy.sh/a b", "https://ntfy.sh/topic?auth=1", "ftp://ntfy.sh/topic"])
def test_ntfy_needs_a_topic(url):
    with pytest.raises(BadSetting):
        channels()["ntfy"].clean({"url": url})


@pytest.mark.parametrize("code, error, unsure, lasting", [(429, "busy", False, False), (500, "server", False, False), (504, "unsure", True, False),
                                                         (404, "refused", False, True), (400, "rejected", False, True), (302, "rejected", False, True)])
def test_what_an_answer_means(server, code, error, unsure, lasting):
    server.how.update(code=code, headers={"Retry-After": "7", "Location": "http://169.254.169.254/"})
    with pytest.raises(NotSent) as found:
        asyncio.run(base.post(f"{server.url}/secret-topic", {}))
    e = found.value
    assert (e.code, e.unsure, e.lasting, e.wait) == (error, unsure, lasting, 7 if code == 429 else 0)
    assert "secret" not in str(e) and len(server.got) == 1


def test_an_answer_that_never_comes_is_unsure(server):
    server.how["hang"] = True
    with pytest.raises(NotSent) as found:
        asyncio.run(base.post(server.url, {}))
    assert found.value.unsure


def test_not_connected_is_not_sent(closed_port):
    with pytest.raises(NotSent) as found:
        asyncio.run(base.post(f"http://127.0.0.1:{closed_port}/x", {}))
    assert found.value.code == "offline" and not found.value.unsure


def test_never_to_a_forbidden_address():
    with pytest.raises(NotSent) as found:
        asyncio.run(base.post("http://169.254.169.254/x", {}))
    assert found.value.code == "refused"


def test_every_channel_and_error_has_words():
    from app.web import text
    for name, way in channels().items():
        for key in (f"channel.{name}.name", f"channel.{name}.about", f"channel.{name}.step.1", *(f"set.{name}.{s.name}{x}" for s in way.settings for x in ("", ".hint"))):
            assert text.has(key), key
    for code in ("offline", "refused", "rejected", "busy", "server", "unsure", "unreadable"):
        assert text.has(f"channel.error.{code}")


def test_private_links_never_reach_the_log(tmp_path):
    """Even with chatty logging, after a real request to a private link."""
    import subprocess
    import sys
    code = ("import asyncio, logging; logging.basicConfig(level=logging.INFO); from app.channels import base\n"
            "try: asyncio.run(base.post('http://127.0.0.1:9/private-token', {}))\nexcept base.NotSent: pass\n"
            "logging.getLogger('httpx').info('HTTP Request: private-token'); logging.getLogger('app.alerts').warning('still here')")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    assert "private-token" not in out.stdout + out.stderr and "still here" in out.stderr, out


@pytest.mark.parametrize("words, shown", [("at fe80::1:2:3 now", "at … now"), ("[2001:db8:0:1::5]:80 x", "[…]:80 x"), ("from 12:30 to 14:15", "from 12:30 to 14:15"), ("took 01:02:03", "took 01:02:03")])
def test_what_counts_as_an_address(words, shown):
    assert alerts.hide(words) == shown
