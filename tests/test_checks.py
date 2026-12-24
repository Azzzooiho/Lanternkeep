import asyncio
import re
from pathlib import Path

import pytest

import app
from app.checks import net, types
from app.checks.base import BadSetting, Context, Setting, duration, seconds
from app.web import text

web, beat = types()["web"], types()["heartbeat"]


def run(url, **more):
    return asyncio.run(web.run(web.clean({"url": url, **more}), Context(1000)))


@pytest.mark.parametrize("mode, more, status, message", [
    ("ok", {}, "ok", "web.ok"), ("ok", {"text": "docker:ok"}, "ok", "web.ok"), ("ok", {"text": "nope"}, "down", "web.no_text"),
    ("error", {}, "down", "web.code"), ("error", {"codes": "500"}, "ok", "web.ok"), ("busy", {}, "down", "web.busy"),
    ("slow", {"slow_ms": 100}, "degraded", "web.slow"), ("hang", {"timeout": 1}, "down", "web.timeout"),
    ("drip", {"timeout": 1, "text": "z"}, "down", "web.timeout"), ("endless", {"text": "z"}, "down", "web.no_text"),
    ("garbage", {}, "down", "web.broken"), ("cut", {"text": "z"}, "down", "web.broken"),
])
def test_web_page(demo, mode, more, status, message):
    demo.mode = mode
    result = run(demo.url, **more)
    assert (result.status, result.message) == (status, message), result


def test_unreachable_is_down_but_a_missing_name_is_unknown(closed_port):
    assert run(f"http://127.0.0.1:{closed_port}/").message == "web.refused"
    result = run("http://no-such-name.invalid/")
    assert (result.status, result.message) == ("unknown", "web.no_name")


def test_redirects_are_not_followed(demo):
    demo.mode = "redirect"
    assert run(demo.url).status == "ok" and demo.hits == 1


def test_proxy_settings_of_the_machine_are_ignored(demo, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    assert run(demo.url).status == "ok"


@pytest.mark.parametrize("ip, fine", [("192.168.1.5", True), ("127.0.0.1", True), ("100.64.0.9", True), ("1.1.1.1", True), ("::1", True), ("fd00::1", True),
                                      ("169.254.169.254", False), ("::ffff:169.254.169.254", False), ("0.0.0.0", False), ("224.0.0.1", False), ("fe80::1", False)])
def test_special_addresses_are_never_contacted(ip, fine):
    assert net.allowed(ip) is fine


@pytest.mark.parametrize("given, name", [
    ({}, "url"), ({"url": "ftp://x"}, "url"), ({"url": "javascript:alert(1)"}, "url"), ({"url": "http://"}, "url"), ({"url": "http://a:99999/"}, "url"),
    ({"url": "http://sam:secret@host/"}, "url"), ({"url": "http://x", "codes": "abc"}, "codes"), ({"url": "http://x", "timeout": 500}, "timeout"),
    ({"url": "http://x", "timeout": True}, "timeout"), ({"url": "http://x", "speed": 1}, "speed"), ({"url": 5}, "url"), ({"url": "http://x\n"}, "url")])
def test_bad_settings_are_named(given, name):
    with pytest.raises(BadSetting) as exc:
        web.clean(given)
    assert exc.value.name == name and text.has(exc.value.key)


def test_durations():
    assert [seconds(x) for x in ("90s", "5m", " 2h ", "1d")] == [90, 300, 7200, 86400]
    assert [duration(x) for x in (90, 300, 7200, 86400, 0)] == ["90s", "5m", "2h", "1d", "0s"]
    with pytest.raises(BadSetting):
        Setting("x", "duration", low=60, high=100).clean("5s")


def judge(now, at=None, status="ok", gaps=(), link=True):
    config = beat.clean({"period": "1h", "grace": "10m"})
    return asyncio.run(beat.run(config, Context(now, {"at": at, "status": status} if link else None, gaps)))


def test_heartbeat():
    assert judge(1000, link=False).message == "heartbeat.no_link"
    assert judge(1000).message == "heartbeat.waiting" and judge(1000).status == "unknown"
    assert judge(5000, at=1000).status == "ok"
    assert judge(1000 + 4200, at=1000).status == "ok" and judge(1000 + 4201, at=1000).message == "heartbeat.late"
    assert judge(2000, at=1000, status="down").message == "heartbeat.said_down"


def test_heartbeat_missed_while_we_were_off_is_not_called_late():
    assert judge(20000, at=1000, gaps=[(2000, 19000)]).message == "heartbeat.missed_maybe"
    assert judge(19000 + 4201, at=1000, gaps=[(2000, 19000)]).status == "down"
    assert judge(20000, at=1000, gaps=[(400, 500)]).status == "down"


def test_a_restart_long_before_or_after_the_due_time_excuses_nothing():
    late = 1000 + 4201
    assert judge(late, at=1000, gaps=[(1500, 1510)]).status == "down"
    assert judge(late, at=1000, gaps=[(4600, 4610)]).message == "heartbeat.missed_maybe"
    assert judge(late + 100, at=1000, gaps=[(late + 20, late + 30)]).status == "down"
    assert judge(late, at=1000, gaps=[(4600, 4610), (1500, 1510)]).status == "unknown"


def test_every_word_exists():
    """Every message, setting and page text a check or template can use is in the translation file."""
    folder, missing = Path(app.__file__).parent, set()
    for path in [*folder.rglob("*.py"), *folder.rglob("*.html")]:
        found = re.findall(r"""["'](?:web|heartbeat|check|port|ping|certificate|dns|service|docker|backup|exporter|ups|speed|internet|proxmox|links|setting|file|home|error|account|login|start)\.[a-z0-9_.]+["']""", path.read_text())
        found += re.findall(r"""\bt\(\s*["'][a-z_]+\.[a-z0-9_.]+["']\s*[,)]""", path.read_text())
        for key in (re.search(r"[a-z_]+\.[a-z0-9_.]+", f)[0] for f in found):
            if not text.has(key) and not key.endswith((".", ".py", ".html", ".db", ".css", ".try")):
                missing.add(key)
    for kind in types().values():
        wanted = [f"check.{kind.name}.name", f"check.{kind.name}.about", *(f"set.{kind.name}.{s.name}" for s in kind.settings)]
        missing |= {k for k in wanted if not text.has(k) and not text.has(f"set.any.{k.split('.')[-1]}")}
    assert not missing - {"ups.load", "ups.model", "ups.status"}  # what a UPS calls its numbers
