import json

import pytest

from app import projects
from app.web import text

GOOD = b"""# my notes stay
name = "Demo"      # the name
group = "Games"

[[checks]]
id = "web"
type = "web"
label = "Page"
every = "2m"
url = "http://demo.lan:8080/"  # its page

[[checks]]
id = "nightly"
type = "heartbeat"
period = "1d"
"""


def put(config, raw, name="demo"):
    config.project_dir.mkdir(parents=True, exist_ok=True)
    (config.project_dir / f"{name}.toml").write_bytes(raw)


def row(conn, slug="demo"):
    return conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()


def keys(conn):
    return [r[0] for r in conn.execute("SELECT key FROM checks WHERE gone_at IS NULL ORDER BY position")]


def test_a_file_becomes_a_project(conn, config):
    put(config, GOOD)
    assert projects.sync(conn, config.project_dir, 100) and not projects.sync(conn, config.project_dir, 101)
    assert (row(conn)["name"], row(conn)["grp"], row(conn)["state"], keys(conn)) == ("Demo", "Games", "active", ["web", "nightly"])
    assert conn.execute("SELECT every FROM checks WHERE key = 'web'").fetchone()[0] == 120


@pytest.mark.parametrize("old, new, line, words", [
    (b'type = "web"', b'type = "wbe"', 7, "wbe"), (b'url = "http', b'url = "htp', 10, "http://"), (b'every = "2m"', b"every = 2", 9, "plain text"),
    (b'every = "2m"', b'every = "1s"', 9, "between"), (b'label = "Page"', b"label = ", 8, "isn't written"), (b'group = "Games"', b'grup = "Games"', 3, "grup"),
    (b'period = "1d"', b"", 12, ""), (b'id = "nightly"', b'id = "web"', 13, "twice"), (b'period = "1d"', b'period = "soon"', 15, "length of time"),
])
def test_a_mistake_keeps_the_last_good_version_and_names_the_line(conn, config, old, new, line, words):
    put(config, GOOD)
    projects.sync(conn, config.project_dir, 100)
    put(config, GOOD.replace(old, new))
    projects.sync(conn, config.project_dir, 200)
    if new == b"":  # leaving the period out is fine: it has a usual value only in the form, so it is asked for
        assert "Fill in" in text.problem_with(json.loads(row(conn)["problem"]))
        return
    said = text.problem_with(json.loads(row(conn)["problem"]))
    assert said.startswith(f"Line {line}:") and words in said, said
    assert keys(conn) == ["web", "nightly"] and row(conn)["state"] == "active"
    put(config, GOOD)
    projects.sync(conn, config.project_dir, 300)
    assert row(conn)["problem"] == ""


@pytest.mark.parametrize("raw", [b"", b"\xff\xfe\x00", b"a" * 70000, b"checks = 5\nname='x'", b"checks = [1]\nname='x'", b"[name]\nx=1", b"x = " + b"[" * 5000])
def test_broken_new_files_are_shown_and_do_not_stop_the_others(conn, config, raw):
    put(config, raw, "bad")
    put(config, GOOD)
    projects.sync(conn, config.project_dir, 100)
    assert text.problem_with(json.loads(row(conn, "bad")["problem"])) and row(conn)["problem"] == ""


def test_editing_keeps_comments(conn, config):
    put(config, GOOD)
    seen = projects.digest(GOOD)
    projects.edit(config.project_dir, "demo", seen, projects.set_values({"name": "Demo 2", "description": "Hi", "group": ""}))
    check = projects.clean_check({"id": "web", "type": "web", "url": "http://demo.lan:9090/", "label": "Page", "affects": "All of it"})
    projects.edit(config.project_dir, "demo", "", projects.put_check(check))
    projects.edit(config.project_dir, "demo", "", projects.drop_check("nightly"))
    raw = projects.read(config.project_dir, "demo").decode()
    assert "# my notes stay" in raw and "# the name" in raw and "nightly" not in raw and "group" not in raw
    made = projects.parse("demo", raw.encode())
    assert (made.name, made.description, made.checks[0].config["url"], made.checks[0].affects, made.checks[0].every) == (
        "Demo 2", "Hi", "http://demo.lan:9090/", "All of it", 60)
    with pytest.raises(projects.Changed):
        projects.edit(config.project_dir, "demo", seen, projects.set_values({"name": "x"}))
    projects.edit(config.project_dir, "demo", "", projects.drop_check("web"))
    projects.edit(config.project_dir, "demo", "", projects.put_check(check))
    assert projects.parse("demo", projects.read(config.project_dir, "demo")).checks == [check]


def test_removed_and_returning_files(conn, config):
    put(config, GOOD)
    projects.sync(conn, config.project_dir, 100)
    (config.project_dir / "demo.toml").unlink()
    projects.sync(conn, config.project_dir, 200)
    assert row(conn)["state"] == "archived" and conn.execute("SELECT count(*) FROM checks").fetchone()[0] == 2
    projects.rebuild(conn, config.project_dir, "demo")
    projects.sync(conn, config.project_dir, 300)
    assert row(conn)["state"] == "active" and keys(conn) == ["web", "nightly"]
    assert conn.execute("SELECT config FROM checks WHERE key = 'web'").fetchone()[0].count("demo.lan:8080") == 1


def test_a_new_address_needs_approval_again(conn, config):
    put(config, GOOD)
    projects.sync(conn, config.project_dir, 100)
    assert not projects.is_approved(conn, 1, ("demo.lan", 8080))
    projects.approve(conn, 1, 100, "web")
    assert projects.is_approved(conn, 1, ("demo.lan", 8080)) and not projects.is_approved(conn, 1, ("demo.lan", 22))


def test_names_for_files():
    assert projects.slugify("Élan & Co!", set()) == "elan-co" and projects.slugify("日本", {"project"}) == "project-2"
    assert projects.slugify("New", set()) == "new-2" and projects.SLUG.fullmatch(projects.slugify("x" * 60, {"x" * 34}))
    with pytest.raises(FileNotFoundError):
        projects.read(__import__("pathlib").Path("/etc"), "../passwd")
