"""Setup code, passwords, two-step login, encrypted secrets and activity."""
import base64
import hashlib
import re
import time

import pytest
from fastapi.testclient import TestClient

from app import activity, db
from app.__main__ import lost_secrets
from app.vault import Unreadable, Vault
from app.web import auth
from app.web.app import create_app
from tests.conftest import ORIGIN, PASSWORD


def start(client, code, **more):
    return client.post("/start", data={"code": code, "name": "sam", "password": PASSWORD, "again": PASSWORD, **more}, follow_redirects=False)


def test_first_account_needs_the_setup_code(browser, config):
    code = config.setup_code_path.read_text()
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code) and config.setup_code_path.stat().st_mode & 0o777 == 0o600
    assert start(browser, "").status_code == start(browser, "AAAA-AAAA").status_code == 400
    assert "setup code isn&#39;t right" in start(browser, "AAAA-AAAA").text
    assert start(browser, code, again="other").status_code == 400 and config.setup_code_path.exists()
    assert start(browser, code.lower().replace("-", " ")).headers["location"] == "/"
    assert not config.setup_code_path.exists()
    assert start(browser, code).headers["location"] == "/login"


def test_setup_code_cannot_be_guessed(browser, config):
    for _ in range(5):
        assert start(browser, "AAAA-AAAA").status_code == 400
    assert start(browser, config.setup_code_path.read_text()).status_code == 429


def test_passwords():
    stored = auth.hash_password("correct horse")
    assert stored.startswith("$argon2id$") and auth.check_password("correct horse", stored) and not auth.check_password("wrong", stored)


def test_old_passwords_still_work_and_get_stronger(browser, config):
    salt = b"s" * 16
    old = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)
    conn = db.connect(config.db_path)
    conn.execute("INSERT INTO users (name, password_hash, created_at) VALUES ('sam', ?, 0)",
                 (f"scrypt$32768$8$1${base64.b64encode(salt).decode()}${base64.b64encode(old).decode()}",))
    assert browser.post("/login", data={"name": "sam", "password": "wrong"}).status_code == 401
    for _ in range(2):
        assert browser.post("/login", data={"name": "sam", "password": PASSWORD}, follow_redirects=False).headers["location"] == "/"
        assert conn.execute("SELECT password_hash FROM users").fetchone()[0].startswith("$argon2id$")


def test_codes_match_the_standard():
    secret = base64.b32encode(b"12345678901234567890").decode()  # the examples of RFC 6238
    for moment, code in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
        assert auth.totp(secret, moment // 30) == code
    assert auth.totp_step(secret, "287 082", 59) == 1 and auth.totp_step(secret, "287082", 89) == 1
    assert auth.totp_step(secret, "287082", 150) is None and auth.totp_step(secret, "287082", 59, after=1) is None


def turn_on(client):
    page = client.get("/settings/two-step").text
    sealed = re.search(r'name="sealed" value="([^"]+)"', page)[1]
    secret = re.search(r"<code>([A-Z2-7 ]+)</code>", page)[1].replace(" ", "")
    now = int(time.time()) // 30
    assert client.post("/settings/two-step/on", data={"sealed": sealed, "code": "000000", "current": PASSWORD}).status_code == 400
    assert client.post("/settings/two-step/on", data={"sealed": sealed, "code": auth.totp(secret, now), "current": "no"}).status_code == 400
    assert client.post("/settings/two-step/on", data={"sealed": "x", "code": auth.totp(secret, now), "current": PASSWORD}).status_code == 400
    done = client.post("/settings/two-step/on", data={"sealed": sealed, "code": auth.totp(secret, now), "current": PASSWORD})
    codes = re.findall(r"<code>([A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4})</code>", done.text)
    assert len(codes) == 8
    return secret, codes, now


def half_way(client):
    client.cookies.clear()
    reply = client.post("/login", data={"name": "sam", "password": PASSWORD}, follow_redirects=False)
    assert reply.headers["location"] == "/login/code" and auth.COOKIE not in reply.cookies
    assert client.get("/", follow_redirects=False).status_code == 303  # not in yet


def test_two_step_login(signed_in, config):
    secret, codes, step = turn_on(signed_in)
    raw = b"".join(p.read_bytes() for p in config.data_dir.rglob("*") if p.is_file())
    assert secret.encode() not in raw and codes[0].replace("-", "").encode() not in raw

    half_way(signed_in)
    assert signed_in.post("/login/code", data={"code": auth.totp(secret, step)}).status_code == 401  # used when turning it on
    assert signed_in.post("/login/code", data={"code": auth.totp(secret, step + 1)}, follow_redirects=False).headers["location"] == "/"
    assert signed_in.get("/", follow_redirects=False).status_code == 200

    half_way(signed_in)
    assert signed_in.post("/login/code", data={"code": codes[0].lower()}, follow_redirects=False).headers["location"] == "/settings/two-step"
    assert "7 unused recovery codes" in signed_in.get("/settings/two-step").text
    half_way(signed_in)
    assert signed_in.post("/login/code", data={"code": codes[0]}).status_code == 401

    signed_in.post("/login/code", data={"code": codes[1]})
    assert signed_in.post("/settings/two-step/off", data={"current": "no"}).status_code == 400
    signed_in.post("/settings/two-step/off", data={"current": PASSWORD})
    signed_in.cookies.clear()
    assert signed_in.post("/login", data={"name": "sam", "password": PASSWORD}, follow_redirects=False).headers["location"] == "/"


def test_codes_cannot_be_guessed_or_skipped(signed_in):
    secret, _, step = turn_on(signed_in)
    signed_in.cookies.clear()
    assert signed_in.post("/login/code", data={"code": auth.totp(secret, step + 1)}, follow_redirects=False).headers["location"] == "/login"
    half_way(signed_in)
    while signed_in.post("/login/code", data={"code": "000000"}).status_code == 401:
        pass
    assert signed_in.post("/login/code", data={"code": auth.totp(secret, step + 1)}).status_code == 429


def test_vault(tmp_path):
    vault = Vault(tmp_path / "key")
    sealed = vault.seal("secret", "a")
    assert vault.open(sealed, "a") == "secret" and "secret" not in sealed and sealed != vault.seal("secret", "a")
    assert (tmp_path / "key").stat().st_mode & 0o777 == 0o600 and [p.name for p in tmp_path.iterdir()] == ["key"]
    for value, purpose, box in ((sealed, "b", vault), (sealed[:-8] + "AAAAAAA=", "a", vault), ("??", "a", vault), (sealed, "a", Vault(tmp_path / "other"))):
        with pytest.raises(Unreadable):
            box.open(value, purpose)


def test_restore_on_another_machine_does_not_lock_you_out(signed_in, config):
    turn_on(signed_in)
    assert not lost_secrets(config)
    config.key_path.unlink()
    assert lost_secrets(config) and not lost_secrets(config)


def test_activity(signed_in, config):
    signed_in.post("/logout")
    signed_in.post("/login", data={"name": PASSWORD, "password": "oops"})
    signed_in.post("/login", data={"name": "sam", "password": PASSWORD})
    page = signed_in.get("/settings/activity").text
    assert "created the account" in page and "refused a wrong name or password" in page and "from 192.168.1.20" in page
    assert PASSWORD not in page
    conn = db.connect(config.db_path)
    conn.execute("UPDATE activity SET at = at - 400 * 86400")
    activity.tidy(conn, int(time.time()))
    assert not activity.latest(conn)


def test_visitors_from_the_internet_are_refused_behind_a_proxy(config):
    with TestClient(create_app(config), client=("127.0.0.1", 1), headers=ORIGIN) as proxy:
        for name in ("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP"):
            assert proxy.get("/login", headers={name: "8.8.8.8"}).status_code == 403
        assert proxy.get("/alive", headers={"X-Forwarded-For": "8.8.8.8, 192.168.1.2"}).status_code == 403
        assert proxy.get("/alive", headers={"X-Forwarded-For": "100.64.0.9, 192.168.1.2"}).status_code == 200
