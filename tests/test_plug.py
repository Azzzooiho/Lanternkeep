"""Plugging in projects: from a real status page to the card, with the demo project of the kit in every mood."""
import importlib.util
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from app import contract, db, projects
from app.engine import reports, status
from app.engine.checker import Checker
from app.vault import Vault
from tests.conftest import wait_for

ROOT = Path(__file__).parent.parent
SMALL = {"contract": 1, "id": "a", "name": "A", "status": "ok"}


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def kit(monkeypatch):
    """The demo project, on a free port."""
    module = load(ROOT / "kit/demo/demo.py")
    server = module.ThreadingHTTPServer(("127.0.0.1", 0), module.Demo)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    module.Demo.url = f"http://127.0.0.1:{server.server_port}"
    yield module.Demo
    server.shutdown()
    server.server_close()


@pytest.fixture
def watching(signed_in, config, monkeypatch):
    """The web app of `signed_in`, with a checker that looks at everything right away."""
    monkeypatch.setattr(status, "RETRY_AFTER", 0.05)
    checker = signed_in.app.state.checker
    checker._vault = Vault(config.key_path)
    checker.start()
    yield signed_in
    checker.stop()


def smart(client, url, **more):
    preview = client.post("/projects/new/look", data={"url": url, **more})
    sealed = re.search(r'name="sealed" value="([^"]+)"', preview.text)
    if not sealed:
        return preview
    contract_id, name = (re.search(rf'name="{n}" [^>]*value="([^"]*)"', preview.text)[1] for n in ("contract_id", "name"))
    return client.post("/projects/new/smart", data={"sealed": sealed[1], "contract_id": contract_id, "name": name, "group": ""})


def states(config, slug="demo-project"):
    with db.connect(config.db_path) as conn:
        return {r["key"]: (r["status"], r["message"]) for r in conn.execute(
            "SELECT c.key, s.status, s.message FROM checks c JOIN check_state s ON s.check_id = c.id JOIN projects p ON p.id = c.project_id "
            "WHERE p.slug = ? AND c.gone_at IS NULL", (slug,))}


def look(client, config, slug="demo-project"):
    """Check now, and wait until it settled."""
    with db.connect(config.db_path) as conn:
        ids = [r[0] for r in conn.execute("SELECT c.id FROM checks c JOIN projects p ON p.id = c.project_id WHERE p.slug = ? AND parent_id IS NULL", (slug,))]
        client.app.state.checker.look_again(ids)
        time.sleep(0.25)
        wait_for(lambda: not conn.execute("SELECT 1 FROM check_state WHERE streak > 0").fetchone())
    return states(config, slug)


def test_preview_then_add(watching, kit, config):
    preview = watching.post("/projects/new/look", data={"url": kit.url})
    assert "Add Demo project?" in preview.text and "Storage used" in preview.text and "2 checks" in preview.text
    assert not list(config.project_dir.iterdir())  # nothing is added by looking
    assert smart(watching, kit.url).status_code == 200
    file = (config.project_dir / "demo-project.toml").read_text()
    assert 'expect_id = "demo"' in file and "Storage" not in file
    wait_for(lambda: len(states(config)) == 3)
    page = watching.get("/projects/demo-project").text
    assert "All orders are on time" in page and "The last order arrived on time" in page and "of 100" in page and "Open Demo project" in page
    assert "Everything is fine" in watching.get("/").text and "Demo project" in watching.get("/").text


@pytest.mark.parametrize("mode, parent, orders", [
    ("degraded", ("degraded", "contract.said"), "degraded"), ("down", ("down", "contract.said"), "down"),
    ("broken", ("unknown", "contract.invalid"), "unknown"), ("invalid", ("unknown", "contract.invalid"), "unknown"),
    ("huge", ("unknown", "contract.invalid"), "unknown"), ("error", ("down", "web.code"), "unknown"), ("frozen", ("unknown", "contract.frozen"), "unknown"),
    ("newer", ("unknown", "contract.invalid"), "unknown"), ("moved", ("unknown", "contract.moved"), "unknown"), ("stale", ("ok", "contract.said"), "unknown"),
    ("hostile", ("ok", "contract.said"), "ok")])
def test_every_mood_and_back(watching, kit, config, mode, parent, orders):
    smart(watching, kit.url)
    wait_for(lambda: len(states(config)) == 3)
    kit.mode = mode
    found = look(watching, config)
    assert found["status-page"] == parent and found["status-page/orders"][0] == orders
    page, home = watching.get("/projects/demo-project").text, watching.get("/").text
    assert "contract." not in re.sub(r"<code>.*?</code>", "", page) and "Everything is fine" not in home or mode == "hostile"
    for evil in ("<script>alert", "<img src=x", "<h1>Hacked", "javascript:", "user:pass", "\u202e"):
        assert evil not in page + home
    kit.mode = "healthy"
    assert {s for s, _ in look(watching, config).values()} == {"ok"}


def test_slow_project_only_hurts_itself(watching, kit, config, monkeypatch):
    from app.checks import contract
    monkeypatch.setattr(contract, "TIMEOUT", 0.4)
    smart(watching, kit.url)
    wait_for(lambda: len(states(config)) == 3)
    kit.mode = "slow"
    started = time.monotonic()
    watching.app.state.checker.look_again([1])
    assert watching.get("/").status_code == 200 and time.monotonic() - started < 1
    wait_for(lambda: states(config)["status-page"] == ("down", "web.timeout"))


def test_checks_and_numbers_may_come_and_go(watching, kit, config):
    smart(watching, kit.url)
    wait_for(lambda: len(states(config)) == 3)
    assert "What this project changed itself" not in watching.get("/projects/demo-project").text
    kit.mode = "grown"
    assert look(watching, config)["status-page/mail"][0] == "ok"
    page = watching.get("/projects/demo-project").text
    assert "New check: Mail" in page and "New number: Mails sent" in page
    kit.mode = "healthy"
    assert "status-page/mail" not in look(watching, config)
    assert "Removed check: Mail" in watching.get("/projects/demo-project").text


def test_another_project_at_the_same_address(watching, kit, config):
    smart(watching, kit.url)
    wait_for(lambda: len(states(config)) == 3)
    file = config.project_dir / "demo-project.toml"
    file.write_text(file.read_text().replace('"demo"', '"other"'))
    watching.app.state.checker.look_again()
    wait_for(lambda: states(config).get("status-page") == ("unknown", "contract.other_id"))
    assert "“demo” instead of “other”" in watching.get("/projects/demo-project").text


def test_token(watching, kit, config, monkeypatch):
    monkeypatch.setattr(kit, "token", "s3cret-token")
    assert "protected with a token" in smart(watching, kit.url).text
    assert "accept the token" in smart(watching, kit.url, token="wrong").text
    assert "no spaces" in smart(watching, kit.url, token="a b\r\nX: y").text
    assert smart(watching, kit.url, token="s3cret-token").status_code == 200
    wait_for(lambda: states(config).get("status-page", [""])[0] == "ok")
    stored = b"".join(p.read_bytes() for p in config.data_dir.rglob("*") if p.is_file())
    assert b"s3cret-token" not in stored and "s3cret-token" not in watching.get("/projects/demo-project/checks/status-page").text
    # Saving the form without typing the token keeps it.
    form = {"url": kit.url, "label": "Status page", "every": "2m", "expect_id": "demo"}
    watching.post("/projects/demo-project/checks/status-page", data=form)
    assert look(watching, config)["status-page"][0] == "ok"
    watching.post("/projects/demo-project/checks/status-page", data={**form, "no_token": "on"})
    assert look(watching, config)["status-page"] == ("unknown", "contract.no_token")


def test_token_never_goes_to_another_address(watching, kit, config, demo, monkeypatch):
    monkeypatch.setattr(kit, "token", "s3cret-token")
    smart(watching, kit.url, token="s3cret-token")
    wait_for(lambda: states(config).get("status-page", [""])[0] == "ok")
    watching.post("/projects/demo-project/checks/status-page", data={"url": demo.url, "label": "x", "every": "1m"})
    assert look(watching, config)["status-page"] == ("unknown", "contract.token_lost")
    assert demo.hits == 0


def test_a_file_can_not_contact_a_new_address(watching, kit, config, demo):
    (config.project_dir / "sneaky.toml").write_text(f'name = "Sneaky"\n[[checks]]\nid = "s"\ntype = "contract"\nurl = "{demo.url}"\n')
    watching.app.state.checker.look_again()
    wait_for(lambda: states(config, "sneaky").get("s") == ("unknown", "check.not_approved"))
    assert demo.hits == 0


def test_when_nothing_answers(signed_in, closed_port):
    page = smart(signed_in, f"127.0.0.1:{closed_port}")  # http:// is added by itself
    assert page.status_code == 422 and "Nothing answers" in page.text and f"http://127.0.0.1:{closed_port}" in page.text
    assert "complete address" in smart(signed_in, "ftp://x").text
    assert signed_in.post("/projects/new/smart", data={"sealed": "x", "name": "y"}).status_code == 400


# --- push ---------------------------------------------------------------------------------------------


@pytest.fixture
def job(watching):
    watching.post("/projects/new", data={"type": "heartbeat", "name": "Nightly", "period": "1h", "grace": "1m"})
    page = watching.post("/projects/nightly/checks/regular-sign-of-life/link").text
    return re.search(r"http://testserver(/push/[\w-]+)", page)[1]


def test_push_with_a_report(watching, config, job):
    body = {**SMALL, "status": "degraded", "summary": "Half done", "metrics": [{"id": "n", "label": "Files", "value": 12}],
            "checks": [{"id": "copy", "label": "Copy", "status": "down", "message": "Disk full", "try": "Make room"}]}
    assert watching.post(job, json=body).text == "thanks\n"
    wait_for(lambda: states(config, "nightly").get("regular-sign-of-life") == ("degraded", "heartbeat.said_degraded"))
    page = watching.get("/projects/nightly").text
    assert "Half done" in page and "Disk full" in page and "Make room" in page and "Files" in page
    time.sleep(0.3)
    assert states(config, "nightly")["regular-sign-of-life/copy"][0] == "down"  # stays true until the next call
    assert watching.post(job).status_code == 200
    wait_for(lambda: states(config, "nightly")["regular-sign-of-life/copy"] == ("unknown", "contract.no_news"))


def test_late_push_makes_its_parts_unknown(watching, config, job):
    watching.post(job, json={**SMALL, "checks": [{"id": "copy", "label": "Copy", "status": "ok"}]})
    wait_for(lambda: states(config, "nightly").get("regular-sign-of-life", [""])[0] == "ok")
    with db.connect(config.db_path) as conn:
        conn.execute("UPDATE push_links SET last_at = last_at - 9000")
    found = look(watching, config, "nightly")
    assert found["regular-sign-of-life"][0] == "down" and found["regular-sign-of-life/copy"][0] == "unknown"


def test_bad_pushes(watching, job):
    reply = watching.post(job, json={**SMALL, "status": "fine"})
    assert reply.status_code == 422 and "“status” must be one of" in reply.text
    assert watching.post(job, content=b"{" + b" " * 70000).status_code == 413
    assert watching.post(job, content=b"just some text").status_code == 200
    assert watching.post("/push/wrong", json=SMALL).status_code == 404
    assert watching.post(job + "?status=unknown").status_code == 422


# --- order, needs, earlier versions, search, tester ---------------------------------------------------


def add(client, name, group=""):
    client.post("/projects/new", data={"type": "heartbeat", "name": name, "group": group, "period": "1d", "grace": "1h"})


def order(client):
    return re.findall(r'<h2><a href="/projects/([\w-]+)"', client.get("/?sort=own").text)


def test_own_order(signed_in):
    for name, group in (("A", "Games"), ("B", "Games"), ("C", "Net"), ("D", "")):
        add(signed_in, name, group)
    assert order(signed_in) == ["a", "b", "c", "d"]
    signed_in.post("/arrange", data={"what": "b", "group": "Games", "move": "up"})
    assert order(signed_in) == ["b", "a", "c", "d"]
    signed_in.post("/arrange", data={"what": "", "group": "Net", "move": "up"})
    assert order(signed_in) == ["c", "b", "a", "d"]
    for what, group, move in (("c", "Net", "up"), ("", "Net", "up"), ("", "Games", "down"), ("", "", "up"), ("nope", "", "up")):
        signed_in.post("/arrange", data={"what": what, "group": group, "move": move})
    assert order(signed_in) == ["c", "b", "a", "d"]
    assert signed_in.get("/arrange").status_code == 200


def test_needs(signed_in, config):
    for name in ("Server", "Magpie", "Bot"):
        add(signed_in, name)
    signed_in.post("/projects/magpie/edit", data={"name": "Magpie", "needs": ["server"]})
    signed_in.post("/projects/bot/edit", data={"name": "Bot", "needs": ["magpie"]})
    assert 'depends_on = ["server"]' in (config.project_dir / "magpie.toml").read_text()
    assert "Needed by" in signed_in.get("/projects/server").text
    circle = signed_in.post("/projects/server/edit", data={"name": "Server", "needs": ["bot"]})
    assert circle.status_code == 400 and "Bot already depends on this project" in circle.text
    conn = db.connect(config.db_path)
    conn.execute("INSERT INTO check_state (check_id, status, since, last_run, message) SELECT id, 'down', ?, ?, 'heartbeat.late' FROM checks", (int(time.time()),) * 2)
    conn.execute("UPDATE check_state SET args = ?", (json.dumps({"at": 1}),))
    assert "The likely cause: Server has a problem" in signed_in.get("/projects/magpie").text
    signed_in.post("/projects/magpie/edit", data={"name": "Magpie"})
    assert "depends_on" not in (config.project_dir / "magpie.toml").read_text()


def test_files_that_depend_on_nothing_or_each_other(signed_in, config):
    (config.project_dir / "x.toml").write_text('name = "X"\ndepends_on = ["y", "ghost"]\n')
    (config.project_dir / "y.toml").write_text('name = "Y"\ndepends_on = ["x"]\n')
    (config.project_dir / "z.toml").write_text('name = "Z"\ndepends_on = ["z"]\n')
    projects.sync(db.connect(config.db_path), config.project_dir, 1)
    page = signed_in.get("/projects/x").text
    assert "ghost" in page and "not watched" in page and "depend on itself" in signed_in.get("/projects/z").text
    signed_in.post("/projects/x/edit", data={"name": "X2"})  # the ghost can't be ticked, so it must survive
    assert '"ghost"' in (config.project_dir / "x.toml").read_text()


def test_go_back_to_earlier_settings(signed_in, config):
    add(signed_in, "Magpie")
    file = config.project_dir / "magpie.toml"
    file.write_text("# my own note\n" + file.read_text())
    signed_in.post("/projects/magpie/edit", data={"name": "Wrong name"})
    signed_in.post("/projects/magpie/checks/regular-sign-of-life/remove")
    first = min(int(v) for v in re.findall(r"/versions/(\d+)", signed_in.get("/projects/magpie").text))
    page = signed_in.post(f"/projects/magpie/versions/{first}").text
    assert "# my own note" in file.read_text() and 'name = "Magpie"' in file.read_text() and "Regular sign of life" in page
    assert len(re.findall(r"/versions/\d+", page)) == 3  # and going back can be undone too
    assert signed_in.post("/projects/other/versions/1").status_code == 404


def test_search_and_pages(signed_in):
    add(signed_in, "Magpie", "Games")
    found = signed_in.get("/search.json").json()
    assert {"name": "Magpie", "about": "Games", "url": "/projects/magpie"} in found and any(f["about"] == "Magpie" for f in found)
    for path in ("/projects/new", "/projects/new?type=contract", "/projects/new?type=web", "/tester", "/contract/v1.schema.json"):
        assert signed_in.get(path).status_code == 200
    signed_in.cookies.clear()
    for path in ("/search.json", "/tester", "/arrange", "/contract/v1.schema.json"):
        assert signed_in.get(path, follow_redirects=False).status_code == 303


def test_tester_page(signed_in, kit):
    assert "This status page is right" in signed_in.post("/tester", data={"url": kit.url}).text
    kit.mode = "invalid"
    page = signed_in.post("/tester", data={"url": kit.url}).text
    assert "doesn&#39;t work yet" in page and "“name” is missing" in page and "“checks[0].status” must be" in page
    page = signed_in.post("/tester", data={"way": "text", "reply": '{"contract":1}</textarea><script>x</script>'}).text
    assert "isn&#39;t correct JSON" in page and "<script>x" not in page
    assert "with remarks" in signed_in.post("/tester", data={"way": "text", "reply": json.dumps({**SMALL, "summary": 5})}).text


# --- kit ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("command", [["python3", "status_page.py"], ["node", "status_page.js"], ["go", "run", "status_page.go"]], ids=lambda c: c[0])
def test_examples(signed_in, closed_port, command, tmp_path):
    if not shutil.which(command[0]):
        pytest.skip(f"{command[0]} is not installed")
    import os
    env = {**os.environ, "PORT": str(closed_port), "HOMELAB_STATUS_TOKEN": "abc", "GOFLAGS": "-mod=mod", "GO111MODULE": "off"}
    program = subprocess.Popen(command, cwd=ROOT / "kit/examples", env=env, start_new_session=True)
    try:
        page = wait_for(lambda: (r := signed_in.post("/tester", data={"url": f"http://127.0.0.1:{closed_port}", "token": "abc"})) and
                        "Nothing answers" not in r.text and r.text, 40)
        assert "This status page is right" in page and "Data updates" in page
        assert "doesn&#39;t work yet" in signed_in.post("/tester", data={"url": f"http://127.0.0.1:{closed_port}"}).text
    finally:
        os.killpg(program.pid, 9)


def test_shell_example():
    import http.server
    got = []

    class Link(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Link)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        import os
        subprocess.run([ROOT / "kit/examples/report.sh"], env={**os.environ, "no_proxy": "127.0.0.1", "LANTERNKEEP_LINK": f"http://127.0.0.1:{server.server_port}/push/x"}, check=True, timeout=20)
    finally:
        server.shutdown()
        server.server_close()
    from app import contract
    assert contract.read(got[0]).summary == "Finished without problems" and not contract.read(got[0]).warnings


def test_a_project_that_invents_names_stays_small(signed_in, config, demo, monkeypatch):
    signed_in.post("/projects/new", data={"type": "web", "name": "Busy", "url": demo.url, "every": "1m"})
    conn = db.connect(config.db_path)
    parent = conn.execute("SELECT * FROM checks").fetchone()
    for i in range(12):
        reply = {**SMALL, "checks": [{"id": f"c{i}-{n}", "label": "x", "status": "ok"} for n in range(50)],
                 "metrics": [{"id": f"m{i}-{n}", "label": "x", "value": n} for n in range(50)]}
        with db.transaction(conn):
            reports.take(conn, parent, contract.read(json.dumps(reply).encode()), 1_800_000_000 + i * 300, confirm=False)
    monkeypatch.setattr(reports, "KEEP_FLIPS", 3)
    conn.executemany("INSERT INTO status_changes (check_id, at, status, message) VALUES (?, ?, 'ok', 'x')", [(parent["id"], i) for i in range(9)])
    reports.tidy(conn, 1_800_004_000)
    count = lambda sql: conn.execute(f"SELECT count(*) FROM {sql}").fetchone()[0]
    assert count("checks WHERE gone_at IS NULL") == 51 and count("checks WHERE gone_at IS NOT NULL") == 100
    assert count("series WHERE key LIKE 'm:%'") == 150 and count("project_changes") == 200
    assert count(f"status_changes WHERE check_id = {parent['id']}") == 3
    conn.close()
