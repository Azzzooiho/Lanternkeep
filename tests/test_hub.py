import html
import http.client
import http.server
import json
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402
import terminal  # noqa: E402
import village  # noqa: E402


def serve(handler):
    server = hub.Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


class Browser:
    def __init__(self, port):
        self.port, self.cookie = port, ""

    def ask(self, method, path, form=None, **headers):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        body = urlencode(form) if form is not None else None
        link.request(method, path, body, {"Cookie": self.cookie, **{k.replace("_", "-"): v for k, v in headers.items()}})
        reply = link.getresponse()
        self.status, self.headers, text = reply.status, reply.headers, reply.read().decode()
        if reply.headers.get("Set-Cookie"):
            self.cookie = reply.headers["Set-Cookie"].split(";")[0]
        link.close()
        return text

    def get(self, path, **headers):
        return self.ask("GET", path, **headers)

    def post(self, path, headers=None, **form):
        return self.ask("POST", path, form, **(headers or {}))


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "DATA", tmp_path / "data")
    monkeypatch.setattr(hub, "guard", hub.Guard())
    monkeypatch.setattr(hub, "dots", hub.Dots())
    server, port = serve(hub.Hub)
    yield Browser(port)
    server.shutdown()


@pytest.fixture
def me(web):
    web.post("/setup", code=hub.new_code(), password="lamp oil 42", again="lamp oil 42")
    assert web.status == 303
    return web


@pytest.fixture
def app():
    """An app whose answer can be changed."""
    class App(http.server.BaseHTTPRequestHandler):
        status, pause, seen = 200, 0, []

        def do_GET(self):
            self.seen.append(self.path)
            time.sleep(self.pause)
            self.send_response(self.status)
            self.end_headers()

        def log_message(self, *_):
            pass
    App.seen = []
    server, App.port = serve(App)
    yield App
    server.shutdown()


def apps():
    return hub.load()["apps"]


def put(*urls):
    data = hub.load()
    data["apps"] = [{"id": f"a{i}", "name": f"App {i}", "url": u} for i, u in enumerate(urls)]
    hub.save(data)


# --- password ---


def test_nobody_gets_in_without_the_private_link(web):
    assert "sudo lanternkeep-password" in web.get("/") and web.status == 403
    web.get("/setup?code=guess")
    assert web.status == 403
    web.post("/setup", code="guess", password="lamp oil 42", again="lamp oil 42")
    assert web.status == 403 and not hub.load()["password"]
    web.post("/login", password="")
    assert web.status == 401


def test_the_link_works_once_and_for_a_day(web, monkeypatch):
    code = hub.new_code()
    assert "Choose a password" in web.get(f"/setup?code={code}")
    assert "at least 8" in web.post("/setup", code=code, password="short", again="short").lower() and web.status == 400
    assert "not the same" in web.post("/setup", code=code, password="lamp oil 42", again="lamp oil 43")
    web.post("/setup", code=code, password="lamp oil 42", again="lamp oil 42")
    assert web.status == 303 and "Add an app" in web.get("/")
    web.get(f"/setup?code={code}")
    assert web.status == 403
    late, now = hub.new_code(), time.time()
    monkeypatch.setattr(hub.time, "time", lambda: now + 86401)
    assert not hub.code_ok(late)


def test_login_logout_and_a_new_password_signs_others_out(me):
    old = me.cookie
    me.post("/logout")
    assert "Password" in me.get("/")
    me.cookie = old
    assert "Password" in me.get("/")
    assert "right" in me.post("/login", password="nope") and me.status == 401
    me.post("/login", password="lamp oil 42")
    assert me.status == 303 and "Add an app" in me.get("/")
    here = me.cookie
    me.post("/setup", code=hub.new_code(), password="another one", again="another one")
    me.cookie = here
    assert "Sign in" in me.get("/")


def test_five_wrong_passwords_mean_waiting(me):
    me.cookie = ""
    assert [me.post("/login", password="x") and me.status for _ in range(5)] == [401] * 5
    assert "15 minutes" in me.post("/login", password="lamp oil 42") and me.status == 429


def test_secrets_are_not_in_the_file(me):
    text = (hub.DATA / "hub.json").read_text()
    assert "lamp oil" not in text and me.cookie.split("=")[1] not in text
    assert (hub.DATA / "hub.json").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("path", ["/", "/app", "/status"])
def test_every_page_needs_the_password(me, path):
    put("http://magpie.lan")
    me.cookie = ""
    assert "magpie" not in me.get(path)
    for p in ("/app", "/remove", "/move"):
        me.post(p, id="a0", name="x", url="http://x.lan", by="1")
    assert apps()[0]["url"] == "http://magpie.lan" and len(apps()) == 1


def test_other_websites_cannot_press_buttons(me):
    put("http://magpie.lan")
    for h in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": f"http://127.0.0.1:{me.port + 1}"}, {"Sec_Fetch_Site": "cross-site"}):
        me.post("/remove", headers=h, id="a0")
        assert me.status == 403
    assert len(apps()) == 1
    me.post("/remove", headers={"Origin": f"http://127.0.0.1:{me.port}"}, id="a0")
    assert apps() == []


def test_only_from_home(me):
    for name in ("X_Forwarded_For", "X_Real_IP", "CF_Connecting_IP"):
        assert "Only at home" in me.get("/", **{name: "8.8.8.8"}) and me.status == 403
    assert "Add an app" in me.get("/", X_Forwarded_For="192.168.1.5, 100.101.1.1")
    assert hub.at_home("::ffff:192.168.1.5") and not hub.at_home("::ffff:8.8.8.8") and not hub.at_home("nonsense")


# --- apps ---


def test_add_change_move_and_remove(me):
    me.post("/app", name="Magpie", url="http://magpie.lan:6247/")
    me.post("/app", name="Hearthkeep", url="https://hearth.lan")
    home = me.get("/")
    assert 'href="http://magpie.lan:6247/"' in home and home.rindex("Magpie") < home.rindex("Hearthkeep")
    first, second = apps()
    me.post("/move", id=first["id"], by="1")
    me.post("/move", id=first["id"], by="1")  # already last
    assert [a["name"] for a in apps()] == ["Hearthkeep", "Magpie"]
    assert "Change Magpie" in me.get(f"/app?id={first['id']}")
    me.post("/app", id=first["id"], name="Magpie 2", url="http://magpie.lan")
    assert [a["name"] for a in apps()] == ["Hearthkeep", "Magpie 2"] and apps()[1]["id"] == first["id"]
    me.post("/remove", id=second["id"])
    me.post("/remove", id="gone")
    assert [a["name"] for a in apps()] == ["Magpie 2"]


@pytest.mark.parametrize("url", ["", "javascript:alert(1)", "ftp://x.lan", "http://", "a b", "http://x:99999", "http://me:secret@x.lan",
                                 "localhost:80", "http://127.0.0.1:8420", "http://[::1", "http://x.lan/\x01"])
def test_wrong_addresses_are_explained(me, url):
    text = me.post("/app", name="Magpie", url=url)
    assert me.status == 400 and 'role="alert"' in text and 'value="Magpie"' in text and apps() == []


def test_the_right_kind_of_address_is_found(monkeypatch):
    monkeypatch.setattr(hub, "answers", lambda url, *_: url.startswith("https"))
    assert hub.clean("Proxmox", "192.168.1.10:8006")[1] == "https://192.168.1.10:8006"
    monkeypatch.setattr(hub, "answers", lambda *_: False)
    assert hub.clean("  New   app ", "new.lan") == ("New app", "http://new.lan")


def test_a_strange_name_stays_text(me):
    me.post("/app", name='"><script>x</script>', url="http://x.lan/?a=\"'<b>")
    for path in ("/", "/?edit=1", f"/app?id={apps()[0]['id']}"):
        text = me.get(path)
        assert "<script>x" not in text and "<b>" not in text and me.status == 200
    assert "script-src 'self'" in me.headers["Content-Security-Policy"]


# --- dots ---


def test_green_and_red(me, app):
    put(f"http://127.0.0.1:{app.port}/x?y=1", "http://127.0.0.1:9/")
    assert json.loads(me.get("/status"))["apps"] == {"a0": True, "a1": False}
    assert app.seen == ["/x?y=1"]
    me.get("/status")
    assert len(app.seen) == 1  # remembered for a while
    for status, ok in ((200, True), (302, True), (401, True), (404, True), (500, True), (502, False), (503, False)):
        app.status = status
        assert hub.answers(f"http://127.0.0.1:{app.port}/") is ok


def test_a_slow_app_holds_nobody_up(me, app):
    app.pause = 30
    put(f"http://127.0.0.1:{app.port}/")
    start = time.monotonic()
    assert json.loads(me.get("/status"))["apps"] == {"a0": False} and time.monotonic() - start < 11


# --- odds and ends ---


def test_nothing_outside_the_static_folder(me):
    for path in ("/static/../hub.py", "/static/hub.py", "/static/", "/nope"):
        me.get(path)
        assert me.status == 404
    for name in hub.FILES:
        assert me.get(f"/static/{name}") if not name.endswith("woff2") else True
    assert me.get("/alive") == "ok"
    me.ask("POST", "/app", {"name": "x" * 30000})
    assert me.status == 413


def test_a_damaged_file_is_never_overwritten(me):
    (hub.DATA / "hub.json").write_text("{broken")
    with pytest.raises(ValueError):
        hub.load()
    assert (hub.DATA / "hub.json").read_text() == "{broken"


def test_many_changes_at_once_all_stay(me):
    todo = [threading.Thread(target=Browser.post, args=(Browser(me.port), "/app"), kwargs={"headers": {"Cookie": me.cookie}, "name": f"App {i}", "url": f"http://{i}.lan"}) for i in range(20)]
    [t.start() for t in todo], [t.join() for t in todo]
    assert len(apps()) == 20 and len(re.findall('class="dot ', me.get("/"))) == 20


# --- the village ---


@pytest.mark.parametrize("n", [0, 1, 3, 12, 30, 200])
def test_every_app_is_one_building(n):
    for shape in village.SHAPES:
        spots = village.cells(shape, n)[0]
        assert len(set(spots)) == len(spots) > n
        drawn = village.draw(tuple(village.House(i, f"App {i}", f"http://{i}.lan", "x", "up", i) for i in range(n)), shape)
        assert drawn.count('<a class="b"') == n and "nan" not in drawn
    assert len({village.looks(i) for i in range(30)}) == 30


def test_online_silent_and_unknown_look_different():
    up, off, unknown = (village.house("inn", 20, s) for s in ("up", "off", ""))
    assert len({up, off, unknown}) == 3 and "fog" in unknown and "fog" not in up + off
    signs = [village.draw((village.House(0, "x", "http://x", "x", s, 0),), "desk").count('class="sign"') for s in ("up", "off", "")]
    assert signs == [0, 1, 0]


def test_the_village_follows_and_is_only_sent_when_it_changed(me, app):
    put(f"http://127.0.0.1:{app.port}/", "http://127.0.0.1:9/")
    home = me.get("/")
    assert home.count('class="fog"') == 4  # two apps, in the phone and the desktop picture
    first = json.loads(me.get(f"/status?mark={re.search('data-mark=.([0-9a-f]+)', home)[1]}"))
    assert "fog" not in first["village"] and first["village"].count('class="sign"') == 2
    assert "village" not in json.loads(me.get(f"/status?mark={first['mark']}"))
    assert "Online" in me.get("/") and "fog" not in me.get("/")


def test_an_app_keeps_its_building_when_it_moves(me):
    for name in "abc":
        me.post("/app", name=name, url=f"http://{name}.lan")
    me.post("/move", id=apps()[0]["id"], by="1")
    me.post("/remove", id=apps()[2]["id"])
    me.post("/app", name="d", url="http://d.lan")
    assert [(a["name"], a["look"]) for a in apps()] == [("b", 1), ("a", 0), ("d", 2)]


@pytest.mark.parametrize("n", [0, 1, 7, 30])
def test_the_fire_lies_inside_the_picture_and_below_the_houses(n):
    houses = tuple(village.House(i, f"App {i}", "http://x.lan/", "", "up", i) for i in range(n))
    for shape in ("phone", "desk"):
        left, top, width, height, strength = map(float, re.search(r'data-fire="([^"]+)"', village.draw(houses, shape))[1].split())
        assert left > 0 and top > 50 and left + width < 100 and top + height < 100 and 0 < strength <= 1


def test_the_fire_is_bigger_when_more_apps_are_awake():
    def strength(*states):
        houses = tuple(village.House(i, "App", "http://x.lan/", "", s, i) for i, s in enumerate(states))
        return float(re.search(r'data-fire="([^"]+)"', village.draw(houses, "desk"))[1].split()[-1])
    assert strength("up", "up") > strength("up", "off") > strength("off", "off") > 0


# --- update button and terminal ---


def test_the_update_button_only_leaves_a_note(me, monkeypatch, tmp_path):
    state = tmp_path / "state"
    monkeypatch.setattr(hub, "UPDATE_STATE", state)
    me.post("/update", command="reboot")
    note = hub.DATA / "update-wanted"
    assert note.read_text() == "" and me.get("/updating/state") == "busy"
    assert "about a minute" in me.get(f"/updating?from={hub.VERSION}")
    long_ago = time.time() - 90
    os.utime(note, (long_ago, long_ago))
    assert me.get("/updating/state") == "failed"  # nobody picked it up
    note.unlink()
    for text, before, words in (("busy", "", "about a minute"), ("failed", "", "The update didn't work"), ("done", hub.VERSION, "already had"), ("done", "0ld", "new version is running")):
        state.write_text(text + "\n")
        assert words in html.unescape(me.get(f"/updating?from={before}"))


def test_terminal_and_update_need_the_password(web):
    for path in ("/terminal", "/terminal/line", "/updating", "/updating/state"):
        assert "xterm" not in web.get(path) and "busy" not in web.get(path)
    web.post("/update")
    assert not (hub.DATA / "update-wanted").exists()


@pytest.fixture
def other_end(tmp_path, monkeypatch):
    """Stands in for terminal.py: remembers what arrives, and can answer."""
    monkeypatch.setattr(hub, "TERMINAL", str(tmp_path / "t.sock"))
    end = socket.socket(socket.AF_UNIX)
    end.bind(hub.TERMINAL)
    end.listen()
    end.settimeout(5)
    yield end
    end.close()


def test_the_terminal_passes_both_ways(me, other_end):
    line = terminal.Line(me.port, me.cookie)
    server, _ = other_end.accept()
    line.type("ls é\n")
    line.size(30, 100)
    want = b"d\x00\x06ls \xc3\xa9\n" + b"r\x00\x04\x00\x1e\x00\x64"
    got = b""
    while len(got) < len(want):
        got += server.recv(100)
    assert got == want
    big = os.urandom(200_000)
    threading.Thread(target=lambda: (server.sendall(big), server.close())).start()
    assert line.read_all() == big and line.why == "The terminal is closed."


def test_closing_the_page_hangs_up(me, other_end):
    line = terminal.Line(me.port, me.cookie)
    server, _ = other_end.accept()
    line.link.close()
    server.settimeout(5)
    assert server.recv(10) == b""


def test_no_terminal_for_others(me, other_end):
    for cookie, origin in (("", None), (me.cookie, "http://evil.example"), (me.cookie, "")):
        with pytest.raises(ConnectionError):
            terminal.Line(me.port, cookie, origin)
    other_end.settimeout(0.3)
    with pytest.raises(TimeoutError):
        other_end.accept()


def test_a_missing_terminal_is_explained(me, monkeypatch, tmp_path):
    monkeypatch.setattr(hub, "TERMINAL", str(tmp_path / "none"))
    line = terminal.Line(me.port, me.cookie)
    assert line.read_all() == b"" and "install command" in line.why


def test_only_the_terminal_page_may_make_styles(me):
    me.get("/terminal")
    assert "'unsafe-inline'" in me.headers["Content-Security-Policy"] and me.headers.get_all("Content-Security-Policy")[1:] == []
    me.get("/")
    assert "unsafe" not in me.headers["Content-Security-Policy"]


def test_a_new_version_never_uses_old_page_files(me):
    assert me.get("/").count(f"?v={hub.VERSION}") == 4


def test_only_awake_houses_move():
    awake, asleep = village.house("inn", 20, "up"), village.house("inn", 20, "off")
    assert 'class="puff' in awake and 'class="lamp' in awake
    assert "puff" not in asleep and "lamp" not in asleep
