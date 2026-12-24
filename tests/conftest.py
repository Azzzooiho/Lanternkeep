from __future__ import annotations

import http.server
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import Config
from app.web import auth
from app.web.app import create_app

ORIGIN = {"Origin": "http://testserver"}
PASSWORD = "long enough pw"


class Demo:
    """A real web server on this machine that can be told to misbehave."""

    def __init__(self):
        demo = self
        self.mode, self.hits, self.seen = "ok", 0, []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                demo.hits += 1
                demo.seen.append(dict(self.headers))
                try:
                    self.reply(demo.mode)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def send(self, code, body=b"hello docker:ok", **headers):
                self.send_response(code)
                for k, v in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(k.replace("_", "-"), v)
                self.end_headers()
                self.wfile.write(body)

            def reply(self, mode):
                if mode == "ok":
                    self.send(200)
                elif mode == "error":
                    self.send(500)
                elif mode == "busy":
                    self.send(502)
                elif mode == "slow":
                    time.sleep(0.3)
                    self.send(200)
                elif mode == "hang":
                    time.sleep(3)
                elif mode == "drip":  # keeps the connection busy without ever finishing
                    self.send_response(200)
                    self.send_header("Content-Length", "1000000")
                    self.end_headers()
                    for _ in range(40):
                        self.wfile.write(b"x")
                        self.wfile.flush()
                        time.sleep(0.1)
                elif mode == "endless":
                    self.send_response(200)
                    self.end_headers()
                    for _ in range(3000):
                        self.wfile.write(b"y" * 65536)
                elif mode == "redirect":
                    self.send(302, b"", Location="http://169.254.169.254/latest/meta-data")
                elif mode == "garbage":
                    self.wfile.write(b"\x00\xff not http at all\r\n\r\n")
                elif mode == "cut":
                    self.send_response(200)
                    self.send_header("Content-Length", "500")
                    self.end_headers()
                    self.wfile.write(b"half")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def demo():
    demo = Demo()
    yield demo
    demo.close()


@pytest.fixture
def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def config(tmp_path):
    return Config(data_dir=tmp_path / "data", run_checker=False)


@pytest.fixture
def conn(config):
    config.project_dir.mkdir(parents=True)
    conn = db.connect(config.db_path)
    db.migrate(conn)
    yield conn
    conn.close()


@pytest.fixture
def browser(config):
    with TestClient(create_app(config), client=("192.168.1.20", 5000), headers=ORIGIN) as client:
        yield client


@pytest.fixture
def signed_in(browser, config):
    reply = browser.post("/start", data={"code": auth.setup_code(config.setup_code_path), "name": "sam", "password": PASSWORD, "again": PASSWORD})
    assert reply.status_code == 200
    return browser


def wait_for(what, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := what():
            return found
        time.sleep(0.05)
    raise AssertionError("it did not happen in time")
