#!/usr/bin/env python3
"""A start page for everything you host yourself. Needs only Python 3.11 or newer, no extra libraries."""
import base64
import hashlib
import hmac
import html
import http.client
import ipaddress
import json
import os
import secrets
import select
import socket
import ssl
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import village

NAME = "Lanternkeep"
PORT = int(os.environ.get("HUB_PORT", "5268"))
DATA = Path(os.environ.get("HUB_DATA", "data"))
STATIC = Path(__file__).resolve().parent / "static"
FILES = {"hub.css": "text/css", "hub.js": "text/javascript", "cosy.js": "text/javascript", "theme.js": "text/javascript", "terminal.js": "text/javascript", "xterm.mjs": "text/javascript", "xterm-fit.mjs": "text/javascript", "xterm.css": "text/css",
         "icon.svg": "image/svg+xml", "young-serif.woff2": "font/woff2"}
VERSION = hashlib.sha256(b"".join(p.read_bytes() for p in [Path(__file__), Path(village.__file__), *(STATIC / n for n in FILES)])).hexdigest()[:10]
UPDATE_STATE = Path("/run/lanternkeep-update/state")  # written by update.sh
INSTALL = "curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/install.sh | sudo bash"
TERMINAL = "/run/lanternkeep-terminal.sock"  # terminal.py listens here; only the hub may connect
STAY = 180 * 86400  # how long you stay signed in
MOST_APPS = 200
HOME_NETWORKS = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10",  # the last one is Tailscale
    "::1/128", "fc00::/7", "fe80::/10")]
COOKIE = "lanternkeep"

lock = threading.RLock()


# --- what is remembered: one readable file ----------------------------------------------------------------


def load() -> dict:
    try:
        return {"apps": [], "password": "", "sessions": {}, **json.loads((DATA / "hub.json").read_text("utf-8"))}
    except FileNotFoundError:
        return {"apps": [], "password": "", "sessions": {}}


def write(name: str, text: str) -> None:
    """Written next to the old file and then swapped, so a power cut never leaves half a file."""
    DATA.mkdir(parents=True, exist_ok=True)
    new = DATA / f".{name}.new"
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    new.replace(DATA / name)


def save(data: dict) -> None:
    write("hub.json", json.dumps(data, indent=2, ensure_ascii=False) + "\n")


# --- password ---------------------------------------------------------------------------------------------


def scramble(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=salt.encode(), n=2**14, r=8, p=5, maxmem=64 * 2**20).hex()


def fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_code() -> str:
    """The private link for choosing a password. It works once, and only for a day."""
    code = secrets.token_urlsafe(18)
    write("setup", json.dumps({"code": fingerprint(code), "until": time.time() + 86400}))
    return code


def code_ok(code: str) -> bool:
    try:
        known = json.loads((DATA / "setup").read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    return time.time() < known["until"] and hmac.compare_digest(known["code"], fingerprint(code))


class Guard:
    """Five wrong passwords, then that device waits 15 minutes."""

    def __init__(self) -> None:
        self.wrong: dict[str, list[float]] = {}

    def blocked(self, who: str) -> bool:
        with lock:
            self.wrong = {k: v for k, v in ((k, [t for t in v if t > time.monotonic() - 900]) for k, v in self.wrong.items()) if v}
            return len(self.wrong.get(who, [])) >= 5

    def note(self, who: str) -> None:
        with lock:
            self.wrong.setdefault(who, []).append(time.monotonic())


guard = Guard()
one_at_a_time = threading.Lock()  # checking a password takes memory on purpose


# --- apps -------------------------------------------------------------------------------------------------


class Mistake(Exception):
    pass


def clean(name: str, address: str) -> tuple[str, str]:
    name, address = " ".join(name.split()), address.strip()
    if not name or len(name) > 40:
        raise Mistake("Give the app a name of at most 40 characters.")
    typed_kind = "://" in address
    try:
        parts = urlsplit(address if typed_kind else "http://" + address)
        host, _ = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or len(address) > 500 or any(c.isspace() or not c.isprintable() for c in address) or parts.scheme not in ("http", "https"):
        raise Mistake("That address doesn't look right. It should be something like 192.168.1.20:8420 or http://magpie.lan.")
    if parts.username is not None or parts.password is not None:
        raise Mistake("Leave the name and password out of the address.")
    if host == "localhost" or host.startswith("127.") or host in ("::1", "0.0.0.0"):
        raise Mistake("This address only works on the server itself. Use the server's own address instead, such as 192.168.1.20.")
    if not typed_kind:  # find out by trying, so nobody has to know
        address = next((a for a in ("http://" + address, "https://" + address) if answers(a, 3)), "http://" + address)
    return name, address


def answers(url: str, patience: float = 4) -> bool:
    """Does the app say anything at all? A login page is fine, "bad gateway" is not."""
    try:
        parts = urlsplit(url)
        if parts.scheme == "https":
            # Home servers sign their own certificate. Nothing private is sent, so that doesn't matter here.
            context = ssl.create_default_context()
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
            link = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=patience, context=context)
        else:
            link = http.client.HTTPConnection(parts.hostname, parts.port, timeout=patience)
        try:
            link.request("GET", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""), headers={"User-Agent": NAME, "Connection": "close"})
            return link.getresponse().status not in (502, 503, 504)
        finally:
            link.close()
    except (OSError, http.client.HTTPException, ValueError):
        return False


class Dots:
    """Green or red for each app. Only looks while someone has the page open, and at most every 20 seconds."""

    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(12)
        self.known: dict[str, tuple[float, bool]] = {}
        self.busy: dict = {}

    def look(self, url: str) -> None:
        ok = answers(url) or answers(url)  # a second try before it turns red
        with lock:
            self.known[url] = (time.monotonic(), ok)
            self.busy.pop(url, None)

    def last(self, url: str) -> str:
        """What is known without looking: "up", "off", or nothing when that was too long ago."""
        with lock:
            at, ok = self.known.get(url, (-99, False))
        return ("up" if ok else "off") if time.monotonic() - at < 60 else ""

    def now(self, urls: list[str]) -> dict[str, bool]:
        with lock:
            self.known = {u: v for u, v in self.known.items() if u in urls}
            for url in dict.fromkeys(urls):
                if url not in self.busy and time.monotonic() - self.known.get(url, (-99, False))[0] > 20:
                    self.busy[url] = None
                    self.busy[url] = self.pool.submit(self.look, url)
            waiting = [f for u, f in self.busy.items() if f and u in urls]
        wait(waiting, timeout=9)
        with lock:
            # An app that is still being looked at after all that time isn't answering.
            return {u: u not in self.busy and self.known.get(u, (0, False))[1] for u in urls}


dots = Dots()


# --- pages ------------------------------------------------------------------------------------------------

e = html.escape


def page(title: str, body: str, kind: str = "") -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="/static/icon.svg">
<script src="/static/theme.js?v={VERSION}"></script><link rel="stylesheet" href="/static/hub.css?v={VERSION}"><script src="/static/hub.js?v={VERSION}" defer></script><script src="/static/cosy.js?v={VERSION}" defer></script></head><body class="{kind}">{body}</body></html>"""


def note(text: str) -> str:
    return f'<p class="note" role="alert">{e(text)}</p>' if text else ""


WORDS = {"up": "Online", "off": "Not answering", "": "Checking…"}


def picture(apps: list[dict]) -> tuple[str, str]:
    """The village as it is now, and a mark that changes when the picture does."""
    houses = tuple(village.House(i, a["name"], a["url"], f"{a['name']}: {WORDS[dots.last(a['url'])]}", dots.last(a["url"]), a.get("look", i))
                   for i, a in enumerate(apps))
    return "".join(village.draw(houses, shape) for shape in village.SHAPES), hashlib.sha256(repr(houses).encode()).hexdigest()[:16]


def tile(app: dict, number: int, count: int, edit: bool) -> str:
    drawn = village.house(*village.looks(app.get("look", number)), "up")
    face = f'<svg class="own" viewBox="-60 -124 120 134" aria-hidden="true">{drawn}</svg><span class="name">{e(app["name"])}</span>'
    if not edit:
        return (f'<li><a class="tile" href="{e(app["url"])}" rel="noreferrer">{face}'
                f'<span class="dot {dots.last(app["url"])}" data-app="{e(app["id"])}">{WORDS[dots.last(app["url"])]}</span></a></li>')
    move = "".join(
        f'<form method="post" action="/move"><input type="hidden" name="id" value="{e(app["id"])}"><input type="hidden" name="by" value="{by}">'
        f'<button class="plain" aria-label="Move {e(app["name"])} {word}"{" disabled" if off else ""}>{arrow}</button></form>'
        for by, word, arrow, off in ((-1, "earlier", "←", number == 0), (1, "later", "→", number == count - 1)))
    return f'<li><div class="tile">{face}<span class="tools">{move}<a class="plain" href="/app?id={e(app["id"])}">Change<span class="hide"> {e(app["name"])}</span></a></span></div></li>'


ATMOSPHERE = """<input type="range" id="volume" min="0" max="1" step="0.05" aria-label="Volume" hidden>
<button type="button" class="plain icon" id="sound" aria-pressed="false" aria-label="Turn the sounds on"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.500v5h3.500L12 18.500v-13L7.500 9.500z"/><path class="on" d="M15.500 9a4 4 0 0 1 0 6M18 6.500a8 8 0 0 1 0 11"/><path class="no" d="M16 9.500l5 5M21 9.500l-5 5"/></svg></button>
<button type="button" class="plain icon" id="theme" aria-label="Switch between day and night"><svg viewBox="0 0 24 24" aria-hidden="true"><path class="moon" d="M20 14.500A8.500 8.500 0 0 1 9.500 4a8.500 8.500 0 1 0 10.500 10.500z"/><g class="sun"><circle cx="12" cy="12" r="4"/><path d="M12 2.500v2M12 19.500v2M2.500 12h2M19.500 12h2M5.300 5.300l1.400 1.400M17.300 17.300l1.400 1.400M5.300 18.700l1.400-1.400M17.300 6.700l1.400-1.400"/></g></svg></button>"""


def terminal() -> str:
    keys = "".join(f'<button type="button" class="plain" data-key="{key}">{word}</button>' for word, key in (("Esc", "\\u001b"), ("Tab", "\\t"), ("Ctrl+C", "\\u0003"), ("↑", "\\u001b[A"), ("↓", "\\u001b[B")))
    return page("Terminal", f"""<header><h1>Terminal</h1><nav>{keys}<a class="button" href="/">Back</a></nav></header>
<main><div id="screen"></div><div id="over" role="status" hidden><p id="why"></p><button type="button" class="button">Open again</button></div>
<p class="hint">Sign in with your Debian name and password. While you type the password, nothing appears. Leaving this page stops what is still running in it.</p></main>
<link rel="stylesheet" href="/static/xterm.css?v={VERSION}"><script type="module" src="/static/terminal.js?v={VERSION}"></script>""", "wideopen")


def update_state() -> str:
    """busy, failed or done."""
    try:
        waiting = time.time() - (DATA / "update-wanted").stat().st_mtime
        return "busy" if waiting < 60 else "failed"  # nobody picked up the note
    except FileNotFoundError:
        pass
    try:
        return UPDATE_STATE.read_text("utf-8").strip()
    except OSError:
        return "done"


def updating(before: str) -> str:
    state = update_state()
    if state == "busy":
        return page("Updating", """<main class="card" id="updating"><h1>Updating…</h1><p role="status">This takes about a minute. The page comes back by itself.</p></main>""", "small")
    if state == "failed":
        return page("Not updated", f"""<main class="card"><h1>The update didn't work</h1><p>Your apps and password are safe, and the version you had is still here. Try again later, or type this on the server to see what goes wrong:</p>
<pre>{e(INSTALL)}</pre><p class="row"><a class="button" href="/">Back</a></p></main>""", "small")
    words = ("Up to date", "You already had the newest version.") if before == VERSION else ("Updated", "The new version is running. Your apps and password are still here.")
    return message(*words)


def home(data: dict, edit: bool) -> str:
    apps = data["apps"]
    tiles = "".join(tile(a, i, len(apps), edit) for i, a in enumerate(apps))
    more = "" if edit or not apps else '<a class="plain" href="/?edit=1">Edit</a>'
    done = '<a class="button" href="/">Done</a>' if edit else ""
    drawn, mark = picture(apps)
    scene = "" if edit else (f'<section class="scene"><div class="picture"><div id="village" data-mark="{mark}">{drawn}</div><canvas id="fire" width="132" height="120" aria-hidden="true"></canvas></div>'
                             '<div class="words"><h2 id="hello">Welcome home</h2><p id="news" role="status">The fire is burning.</p></div></section>')
    atmosphere = "" if edit else ATMOSPHERE + '<a class="plain icon wide" href="/terminal"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 7l5 5-5 5M12.500 17H19"/></svg><span>Terminal</span></a>'
    empty = "" if apps else '<p class="empty">Add your first app. After that, one click opens it.</p>'
    return page(NAME, f"""<header><h1><img src="/static/icon.svg" alt="" width="34" height="34">{NAME}</h1><nav>{atmosphere}{more}{done}</nav></header>
<main>{village.DEFS}{scene}{empty}<ul class="apps">{tiles}<li><a class="tile add" href="/app"><span class="plot" aria-hidden="true">+</span><span class="name">Add an app</span></a></li></ul></main>
<footer><form method="post" action="/update" data-ask="Look for a new version and install it? This page is away for about a minute."><button class="plain">Update</button></form><form method="post" action="/logout"><button class="plain">Sign out</button></form></footer>""")


def app_form(app: dict, problem: str = "") -> str:
    old = bool(app.get("id"))
    remove = f"""<form method="post" action="/remove" data-ask="Remove {e(app['name'])} from this page? The app itself keeps running."><input type="hidden" name="id" value="{e(app['id'])}">
<button class="plain danger">Remove from this page</button></form>""" if old else ""
    return page(NAME, f"""<main class="card"><h1>{"Change " + e(app["name"]) if old else "Add an app"}</h1>{note(problem)}
<form method="post" action="/app"><input type="hidden" name="id" value="{e(app.get("id", ""))}">
<label>Name<input name="name" value="{e(app.get("name", ""))}" maxlength="40" required autofocus placeholder="Magpie"></label>
<label>Address<input name="url" value="{e(app.get("url", ""))}" maxlength="500" required inputmode="url" autocapitalize="none" autocorrect="off" spellcheck="false" placeholder="192.168.1.20:6247"></label>
<p class="hint">What you normally type in the browser. You only do this once.</p>
<p class="row"><button class="button">Save</button><a class="plain" href="/">Cancel</a></p></form>{remove}</main>""", "small")


def login_form(problem: str = "") -> str:
    return page(NAME, f"""<main class="card"><h1><img src="/static/icon.svg" alt="" width="34" height="34">{NAME}</h1>{note(problem)}
<form method="post" action="/login"><label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label>
<p class="row"><button class="button">Sign in</button></p></form>
<p class="hint">Forgot it? Type this on the server: <code>sudo lanternkeep-password</code></p></main>""", "small")


def setup_form(code: str, problem: str = "") -> str:
    return page(NAME, f"""<main class="card"><h1>Choose a password</h1>{note(problem)}
<form method="post" action="/setup"><input type="hidden" name="code" value="{e(code)}">
<label>Password<input type="password" name="password" minlength="8" maxlength="200" autocomplete="new-password" required autofocus></label>
<label>Again<input type="password" name="again" maxlength="200" autocomplete="new-password" required></label>
<p class="hint">At least 8 characters.</p><p class="row"><button class="button">Save</button></p></form></main>""", "small")


def message(title: str, text: str) -> str:
    return page(NAME, f'<main class="card"><h1>{e(title)}</h1><p>{e(text)}</p><p class="row"><a class="button" href="/">Go to the start page</a></p></main>', "small")


NO_LINK = ("This link doesn't work any more", "Type this on the server to get a new one: sudo lanternkeep-password")


# --- the web server ---------------------------------------------------------------------------------------


def at_home(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.strip().strip("[]").split("%")[0])
    except ValueError:
        return False
    return any((getattr(ip, "ipv4_mapped", None) or ip) in network for network in HOME_NETWORKS)


RULES = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
         "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")


class Line:
    """A WebSocket: an open line between the page and the server, for the terminal."""

    def __init__(self, connection: socket.socket) -> None:
        self.connection, self.sending = connection, threading.Lock()
        connection.settimeout(20)

    def send(self, kind: int, data: bytes) -> None:
        size = bytes([len(data)]) if len(data) < 126 else b"\x7e" + struct.pack(">H", len(data))
        with self.sending:
            self.connection.sendall(bytes([0x80 | kind]) + size + data)

    def close(self, why: str) -> None:
        try:
            self.send(8, struct.pack(">H", 1000) + why.encode()[:120])
        except OSError:
            pass

    def exactly(self, size: int) -> bytes:
        got = b""
        while len(got) < size:
            new = self.connection.recv(size - len(got))
            if not new:
                raise ConnectionError
            got += new
        return got

    def receive(self) -> tuple[int, bytes]:
        first, size = self.exactly(2)
        if not size & 0x80:
            raise ConnectionError  # browsers always mask
        size &= 0x7F
        if size >= 126:
            size = int.from_bytes(self.exactly(2 if size == 126 else 8))
        if size > 65000:
            raise ConnectionError
        mask = self.exactly(4)
        return first & 0x0F, bytes(b ^ mask[i % 4] for i, b in enumerate(self.exactly(size)))


class Hub(BaseHTTPRequestHandler):
    timeout = 15
    server_version, sys_version = NAME, ""

    def log_message(self, *_: object) -> None:  # addresses can hold private links
        pass

    def send(self, body: str | bytes, status: int = 200, kind: str = "text/html; charset=utf-8", **headers: str) -> None:
        raw = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        for key, value in {"Content-Type": kind, "Content-Length": str(len(raw)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                           "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
                           "Content-Security-Policy": RULES,
                           **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def go(self, where: str, **headers: str) -> None:
        self.send("", 303, Location=where, **headers)

    def welcome(self) -> bool:
        """Only the home network and Tailscale, also when something in between passes visitors on."""
        passed_on = [a for h in ("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP") for v in self.headers.get_all(h, []) for a in v.split(",")]
        if all(at_home(a) for a in [self.client_address[0], *passed_on]):
            return True
        self.send(message("Only at home", "This page can only be opened from your home network or through Tailscale."), 403)
        return False

    def token(self) -> str:
        try:
            found = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            return ""
        return found.value if found else ""

    def signed_in(self, data: dict) -> bool:
        return data["sessions"].get(fingerprint(self.token()), 0) > time.time()

    def start_session(self, data: dict) -> str:
        token = secrets.token_urlsafe(32)
        still = {k: v for k, v in data["sessions"].items() if v > time.time()}
        data["sessions"] = {**dict(list(still.items())[-49:]), fingerprint(token): int(time.time()) + STAY}
        return f"{COOKIE}={token}; Path=/; Max-Age={STAY}; HttpOnly; SameSite=Lax"

    def do_GET(self) -> None:
        if not self.welcome():
            return
        parts = urlsplit(self.path)
        ask = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if parts.path == "/alive":
            return self.send("ok", kind="text/plain")
        if parts.path.startswith("/static/"):
            name = parts.path.removeprefix("/static/")
            if name not in FILES:
                return self.send(message("Nothing here", "This page doesn't exist."), 404)
            return self.send((STATIC / name).read_bytes(), kind=FILES[name], Cache_Control="max-age=3600")
        if parts.path == "/setup":
            code = ask.get("code", "")
            return self.send(setup_form(code)) if code_ok(code) else self.send(message(*NO_LINK), 403)
        with lock:
            data = load()
        if not self.signed_in(data):
            if parts.path == "/status":
                return self.send("{}", 401, "application/json")
            if not data["password"]:
                return self.send(message("Almost ready", "Open the private link that the installer showed. To get a new one, type this on the server: "
                                                         "sudo lanternkeep-password"), 403)
            return self.send(login_form())
        if parts.path == "/":
            return self.send(home(data, "edit" in ask))
        if parts.path == "/status":
            now = dots.now([a["url"] for a in data["apps"]])
            drawn, mark = picture(data["apps"])
            reply = {"apps": {a["id"]: now[a["url"]] for a in data["apps"]}}
            if ask.get("mark") != mark:
                reply |= {"mark": mark, "village": drawn}
            return self.send(json.dumps(reply), kind="application/json")
        if parts.path == "/terminal":
            return self.send(terminal(), Content_Security_Policy=RULES.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'"))  # the screen makes its own styles
        if parts.path == "/terminal/line":
            return self.terminal_line()
        if parts.path == "/updating":
            return self.send(updating(ask.get("from", "")))
        if parts.path == "/updating/state":
            return self.send(update_state(), kind="text/plain")
        if parts.path == "/app":
            app = next((a for a in data["apps"] if a["id"] == ask.get("id")), {})
            return self.send(app_form(app))
        self.send(message("Nothing here", "This page doesn't exist."), 404)

    do_HEAD = do_GET

    def terminal_line(self) -> None:
        """Passes on what is typed and shown. Signing in to the server happens at the other end, in terminal.py."""
        key, origin = self.headers.get("Sec-WebSocket-Key", ""), self.headers.get("Origin", "")
        if not key or self.command != "GET" or self.headers.get("Upgrade", "").lower() != "websocket" or urlsplit(origin).netloc != self.headers.get("Host"):
            return self.send(message("Nothing here", "This page doesn't exist."), 404)  # other websites get no line either
        self.close_connection = True
        accept = base64.b64encode(hashlib.sha1(key.encode() + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        self.connection.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        line, server = Line(self.connection), socket.socket(socket.AF_UNIX)
        try:
            server.connect(TERMINAL)
        except OSError:
            server.close()
            return line.close("The terminal isn't installed yet. Run the install command on the server once more.")
        why = ["The terminal is closed."]

        def show() -> None:
            try:
                while shown := server.recv(32768):
                    line.send(2, shown)
            except OSError:
                pass
            line.close(why[0])
            try:
                self.connection.shutdown(socket.SHUT_RD)  # wakes the loop below
            except OSError:
                pass
        reader = threading.Thread(target=show, daemon=True)
        reader.start()
        try:
            while True:
                if not select.select([self.connection], [], [], 20)[0]:
                    with lock:
                        still = self.signed_in(load())
                    if not still:
                        why[0] = "You are signed out of the hub, so the terminal is closed too."
                        break
                    line.send(9, b"")
                    continue
                kind, data = line.receive()
                if kind == 2:
                    server.sendall(b"d" + struct.pack(">H", len(data)) + data)
                elif kind == 1:
                    rows, columns = (min(max(int(n), 1), 1000) for n in data.split())
                    server.sendall(b"r" + struct.pack(">HHH", 4, rows, columns))
                elif kind == 8:
                    break
        except (OSError, ValueError):
            pass
        try:
            server.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        reader.join(5)
        server.close()

    def do_POST(self) -> None:
        if not self.welcome():
            return
        origin = self.headers.get("Origin")
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none") or (origin and urlsplit(origin).netloc != self.headers.get("Host")):
            return self.send(message("That didn't come from this page", "Go back to the start page and try again."), 403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = -1
        if not 0 <= size <= 20000:
            return self.send(message("Too much text", "Go back and make it shorter."), 413)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(size).decode("utf-8", "replace"), keep_blank_values=True).items()}
        who, path = self.client_address[0], urlsplit(self.path).path

        if path == "/setup":
            return self.choose_password(form)
        if path == "/login":
            return self.login(form, who)
        with lock:
            allowed = self.signed_in(load())
        if not allowed:
            return self.go("/")
        if path == "/app":
            return self.save_app(form)
        if path == "/update":
            write("update-wanted", "")
            return self.go(f"/updating?from={VERSION}")
        with lock:
            data = load()
            apps = data["apps"]
            at = next((i for i, a in enumerate(apps) if a["id"] == form.get("id")), None)
            if path == "/logout":
                data["sessions"].pop(fingerprint(self.token()), None)
                save(data)
                return self.go("/", Set_Cookie=f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
            if path == "/remove":
                if at is not None:
                    apps.pop(at)
                    save(data)
                return self.go("/")
            if path == "/move":
                to = (at or 0) + (1 if form.get("by") == "1" else -1)
                if at is not None and 0 <= to < len(apps):
                    apps[at], apps[to] = apps[to], apps[at]
                    save(data)
                return self.go("/?edit=1")
        self.send(message("Nothing here", "This page doesn't exist."), 404)

    def choose_password(self, form: dict) -> None:
        code, password = form.get("code", ""), form.get("password", "")
        if not code_ok(code):
            return self.send(message(*NO_LINK), 403)
        if not 8 <= len(password) <= 200:
            return self.send(setup_form(code, "Use at least 8 characters."), 400)
        if password != form.get("again"):
            return self.send(setup_form(code, "Those two are not the same. Type them again."), 400)
        salt = secrets.token_hex(16)
        with one_at_a_time:
            scrambled = scramble(password, salt)
        with lock:
            if not code_ok(code):
                return self.send(message(*NO_LINK), 403)
            data = load()
            data["password"], data["sessions"] = f"{salt}${scrambled}", {}  # other devices sign in again
            cookie = self.start_session(data)
            save(data)
            (DATA / "setup").unlink(missing_ok=True)
        self.go("/", Set_Cookie=cookie)

    def login(self, form: dict, who: str) -> None:
        with one_at_a_time:
            if guard.blocked(who):
                return self.send(login_form("Too many wrong passwords. Wait 15 minutes, then try again."), 429)
            with lock:
                salt, _, known = load()["password"].partition("$")
            right = bool(known) and hmac.compare_digest(known, scramble(form.get("password", "")[:200], salt))
            if not right:
                guard.note(who)
                return self.send(login_form("That password isn't right."), 401)
        with lock:
            data = load()
            cookie = self.start_session(data)
            save(data)
        self.go("/", Set_Cookie=cookie)

    def save_app(self, form: dict) -> None:
        typed = {"id": form.get("id", ""), "name": form.get("name", ""), "url": form.get("url", "")}
        try:
            name, url = clean(typed["name"], typed["url"])
        except Mistake as problem:
            return self.send(app_form(typed, str(problem)), 400)
        with lock:
            data = load()
            app = next((a for a in data["apps"] if a["id"] == typed["id"]), None)
            if app:
                app.update(name=name, url=url)
            elif len(data["apps"]) >= MOST_APPS:
                return self.send(app_form(typed, f"There is room for {MOST_APPS} apps. Remove one first."), 400)
            else:
                taken = {a.get("look", i) for i, a in enumerate(data["apps"])}
                look = next(n for n in range(MOST_APPS + 1) if n not in taken)  # keeps its building when it moves
                data["apps"].append({"id": secrets.token_hex(4), "name": name, "url": url, "look": look})
            save(data)
        self.go("/")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *_: object) -> None:  # a visitor who hangs up halfway is no news
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(*_)


def main() -> None:
    if sys.argv[1:] == ["setup-code"]:
        print(new_code())
    elif sys.argv[1:] == ["has-password"]:
        sys.exit(0 if load()["password"] else 1)
    else:
        load()  # a damaged file stops here, with its reason in the log
        print(f"{NAME} listens on port {PORT}", flush=True)
        Server(("0.0.0.0", PORT), Hub).serve_forever()


if __name__ == "__main__":
    main()
