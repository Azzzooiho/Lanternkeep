"""The real checker against a real, misbehaving web server."""
import time

import pytest

from app import backup, db, projects
from app.config import Config
from app.engine import status
from app.engine.checker import Checker
from tests.conftest import wait_for


@pytest.fixture
def running(conn, config, monkeypatch):
    monkeypatch.setattr(status, "RETRY_AFTER", 0.1)
    made = []

    def start():
        checker = Checker(lambda: db.connect(config.db_path), config.project_dir)
        checker.start()
        made.append(checker)
        return checker
    yield start
    for checker in made:
        checker.stop()


def add(conn, config, name, url, approve=True, **more):
    check = projects.clean_check({"id": "web", "type": "web", "url": url, **more})
    slug = projects.create(config.project_dir, name, {}, check, set())
    projects.sync(conn, config.project_dir, int(time.time()))
    project = conn.execute("SELECT id FROM projects WHERE slug = ?", (slug,)).fetchone()[0]
    if approve:
        projects.approve(conn, project, 1, "web")
    return conn.execute("SELECT id FROM checks WHERE project_id = ?", (project,)).fetchone()[0]


def now(conn, check):
    row = conn.execute("SELECT status, message FROM check_state WHERE check_id = ?", (check,)).fetchone()
    return tuple(row) if row else (None, None)


def test_goes_down_and_comes_back(conn, config, demo, running):
    check = add(conn, config, "Demo", demo.url)
    checker = running()
    wait_for(lambda: now(conn, check)[0] == "ok")
    demo.mode = "error"
    checker.look_again([check])
    wait_for(lambda: now(conn, check) == ("down", "web.code"))
    demo.mode = "ok"
    checker.look_again([check])
    wait_for(lambda: now(conn, check)[0] == "ok")
    assert [r[0] for r in conn.execute("SELECT status FROM status_changes ORDER BY id")] == ["ok", "down", "ok"]


def test_nothing_is_sent_without_approval(conn, config, demo, running):
    check = add(conn, config, "Demo", demo.url, approve=False)
    running()
    time.sleep(0.8)
    assert demo.hits == 0 and now(conn, check)[0] in (None, "unknown")
    wait_for(lambda: conn.execute("SELECT message FROM check_state").fetchone()["message"] == "check.not_approved" or None)


def test_stuck_and_broken_projects_do_not_hold_up_others(conn, config, demo, running, monkeypatch):
    from app.checks import types
    demo.mode = "hang"
    for i in range(7):
        add(conn, config, f"Stuck {i}", demo.url, timeout=3)

    async def explode(*_):
        raise RuntimeError("a bug in a check")
    beat = conn.execute  # keep a name for the connection's own method
    slug = projects.create(config.project_dir, "Buggy", {}, projects.clean_check({"id": "b", "type": "heartbeat", "period": "1d"}), set())
    monkeypatch.setattr(type(types()["heartbeat"]), "run", explode)
    from tests.conftest import Demo
    healthy = Demo()
    good = add(conn, config, "Zz healthy", healthy.url)
    checker = running()
    started = time.monotonic()
    wait_for(lambda: now(conn, good)[0] == "ok", 2.5)
    assert time.monotonic() - started < 2.5 and checker.alive
    wait_for(lambda: beat("SELECT message FROM check_state s JOIN checks c ON c.id = s.check_id JOIN projects p ON p.id = c.project_id "
                          "WHERE p.slug = ? AND message = 'check.crashed'", (slug,)).fetchone())
    healthy.close()


def test_hand_written_file_is_picked_up(conn, config, demo, running, monkeypatch):
    monkeypatch.setattr("app.engine.checker.FILES_EVERY", 0.2)
    monkeypatch.setattr("app.engine.checker.GAP", 1e9)
    running()
    (config.project_dir / "by-hand.toml").write_text('name = "By hand"\n')
    wait_for(lambda: conn.execute("SELECT 1 FROM projects WHERE slug = 'by-hand'").fetchone())


def test_restart_keeps_history_and_records_the_gap(conn, config, demo, running):
    check = add(conn, config, "Demo", demo.url)
    first = running()
    wait_for(lambda: now(conn, check)[0] == "ok")
    first.stop()
    assert db.setting(conn, "stopped") == "1" and not first.alive
    conn.execute("UPDATE settings SET value = value - 600 WHERE name = 'alive_at'")
    running()
    gap = wait_for(lambda: conn.execute("SELECT * FROM own_gaps").fetchone())
    assert gap["cause"] == "stopped" and gap["ended_at"] - gap["started_at"] >= 600
    assert [r[0] for r in conn.execute("SELECT status FROM status_changes")] == ["ok"]


def test_the_checker_survives_its_own_trouble(conn, config, running, monkeypatch):
    calls = []
    real = projects.sync

    def flaky(*args):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("disk hiccup")
        return real(*args)
    monkeypatch.setattr(projects, "sync", flaky)
    checker = running()
    wait_for(lambda: len(calls) > 1, 8)
    assert checker.alive


def test_backup_and_restore(conn, config, tmp_path):
    import tarfile
    conn.execute("INSERT INTO users (id, name, password_hash, created_at) VALUES (1, 'sam', 'x', 0)")
    add(conn, config, "Demo", "http://demo.lan/")
    config.key_path.write_bytes(b"k" * 32)
    saved = backup.save(config)
    assert saved.stat().st_mode & 0o777 == 0o600
    add(conn, config, "Later", "http://later.lan/")
    before = backup.restore(config, saved)
    assert before and conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
    assert [p.name for p in config.project_dir.glob("*.toml")] == ["demo.toml"] and config.key_path.read_bytes() == b"k" * 32
    with tarfile.open(saved) as tar:
        assert sorted(tar.getnames()) == ["app.db", "projects/demo.toml"]  # never the key that opens the secrets
    empty = Config(data_dir=tmp_path / "other")  # moving to a new machine
    backup.restore(empty, before)
    assert len(list(empty.project_dir.glob("*.toml"))) == 2
    assert not [p for p in config.data_dir.iterdir() if p.name.startswith(".")]


def test_bad_backups_change_nothing(conn, config, tmp_path):
    import io
    import tarfile
    conn.execute("INSERT INTO users (id, name, password_hash, created_at) VALUES (1, 'sam', 'x', 0)")
    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as tar:
        info = tarfile.TarInfo("projects/../../../evil.toml")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    cut = tmp_path / "cut.tar.gz"
    cut.write_bytes(backup.save(config).read_bytes()[:900])
    text = tmp_path / "text.tar.gz"
    text.write_text("hello")
    for bad in (evil, cut, text, tmp_path / "missing"):
        with pytest.raises(ValueError):
            backup.restore(config, bad)
    assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 1 and not (tmp_path / "evil.toml").exists()


def test_a_failed_update_leaves_the_data_alone(conn, config, monkeypatch):
    real = db.migrations()
    monkeypatch.setattr(db, "migrations", lambda: [*real, (99, "CREATE TABLE half (x); INSERT INTO nowhere VALUES (1);")])
    saved = []
    with pytest.raises(Exception):
        db.migrate(conn, lambda: saved.append(1))
    assert saved and db.version(conn) == real[-1][0]
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'half'").fetchone()
    monkeypatch.setattr(db, "migrations", lambda: [(0, "")])
    with pytest.raises(db.DatabaseTooNew):
        db.migrate(conn)
