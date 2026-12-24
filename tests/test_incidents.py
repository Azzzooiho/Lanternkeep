"""From failing checks to problems, with a clock that the tests move."""
import json

import pytest

from app import projects
from app.engine import incidents
from app.engine.checker import turned_back

T = 1_790_000_000


class World:
    """Projects with one check each, whose state the test decides."""

    def __init__(self, conn):
        self.conn, self.now, self.ids = conn, T, {}

    def project(self, name, needs=(), alerts="", config=None, checks=("web",)):
        p = self.conn.execute("INSERT INTO projects (slug, name, description, link, grp, state, alerts, file_hash, added_at, position) "
                              "VALUES (?, ?, '', '', '', 'active', ?, 'x', ?, 0)", (name.lower(), name, alerts, T)).lastrowid
        for n in needs:
            self.conn.execute("INSERT INTO dependencies (project_id, needs) VALUES (?, ?)", (p, n.lower()))
        for i, key in enumerate(checks):
            c = self.conn.execute("INSERT INTO checks (project_id, key, type, label, affects, every, config, position) VALUES (?, ?, 'web', ?, '', 60, ?, ?)",
                                  (p, key, key.title(), json.dumps({"url": "http://127.0.0.1:1/", **(config or {})}), i)).lastrowid
            self.ids[name if i == 0 else f"{name}.{key}"] = c
            self.conn.execute("INSERT INTO check_state (check_id, status, since, last_run, last_good, message) VALUES (?, 'ok', ?, ?, ?, 'web.ok')", (c, T, T, T))

    def set(self, status, *names, message=None):
        for n in names:
            self.conn.execute("UPDATE check_state SET status = ?, since = ?, message = ?, last_run = ?, args = ? WHERE check_id = ?",
                              (status, self.now, message or ("web.ok" if status == "ok" else "web.refused"), self.now, '{"n": 5}', self.ids[n]))
        self.look()

    def look(self):
        incidents.look(self.conn, self.now)

    def wait(self, seconds, step=10):
        end = self.now + seconds
        while self.now < end:
            self.now = min(end, self.now + step)
            self.look()

    def open(self):
        return self.conn.execute("SELECT * FROM incidents WHERE ended_at IS NULL ORDER BY id").fetchall()

    def all(self):
        return self.conn.execute("SELECT * FROM incidents ORDER BY id").fetchall()

    def members(self, incident):
        return {r[0] for r in self.conn.execute("SELECT p.name FROM incident_checks m JOIN checks c ON c.id = m.check_id JOIN projects p ON p.id = c.project_id "
                                                "WHERE m.incident_id = ?", (incident,))}

    def kinds(self, incident):
        return [r[0] for r in self.conn.execute("SELECT kind FROM incident_events WHERE incident_id = ? ORDER BY at, id", (incident,))]


@pytest.fixture
def world(conn):
    return World(conn)


def test_one_failure_from_start_to_end(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    [i] = world.open()
    assert (i["name"], i["level"], i["status"], i["started_at"]) == ("Magpie", "urgent", "down", T)
    world.wait(300)
    world.set("ok", "Magpie")
    assert len(world.open()) == 1  # not over before it stays well
    world.wait(incidents.STEADY)
    [i] = world.all()
    assert i["ended_at"] == T + 300 and world.kinds(i["id"]) == ["failed", "recovered", "ended"]


def test_looking_twice_changes_nothing(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    before = list(world.conn.iterdump())
    world.look()
    world.look()
    assert list(world.conn.iterdump()) == before


def test_fifteen_projects_on_one_host_are_one_problem(world):
    world.project("Host")
    apps = [f"App{n}" for n in range(15)]
    for a in apps:
        world.project(a, needs=["Host"])
    # The apps are noticed first, one after the other, and the host last.
    for a in apps:
        world.now += 2
        world.set("down", a)
    world.now += 5
    world.set("down", "Host")
    [i] = world.open()
    assert i["name"] == "Host" and world.members(i["id"]) == {"Host", *apps} and "cause" in world.kinds(i["id"])
    assert i["started_at"] == T + 2


def test_a_chain_leads_to_the_deepest_cause(world):
    world.project("Host")
    world.project("Database", needs=["Host"])
    world.project("Shop", needs=["Database"])
    world.set("down", "Shop")
    world.set("down", "Host")
    world.now += 10
    world.set("down", "Database")
    [i] = world.open()
    assert i["name"] == "Host" and len(world.members(i["id"])) == 3


def test_unrelated_failures_stay_apart(world):
    world.project("Host")
    world.project("Magpie", needs=["Host"])
    world.project("Router")
    world.set("down", "Magpie", "Router")
    assert {i["name"] for i in world.open()} == {"Magpie", "Router"}


def test_an_old_small_problem_is_no_explanation(world):
    world.project("Host")
    world.project("Magpie", needs=["Host"])
    world.set("degraded", "Host")
    world.wait(3600, 60)
    world.set("down", "Magpie")
    assert [i["name"] for i in world.open()] == ["Host", "Magpie"]


def test_projects_that_need_each_other_do_no_harm(world):
    world.project("A", needs=["B"])
    world.project("B", needs=["A"])
    world.set("down", "A", "B")
    assert len(world.open()) == 1


def test_flapping_is_one_unstable_problem(world):
    world.project("Magpie")
    for _ in range(12):
        world.set("down", "Magpie")
        world.wait(60)
        world.set("ok", "Magpie")
        world.wait(180)
    assert len(world.all()) <= 4 and world.all()[-1]["flips"] >= incidents.FLIPS
    [i] = world.open()
    assert "unstable" in world.kinds(i["id"]) or i["flips"] >= incidents.FLIPS
    world.wait(incidents.SHAKY)
    assert not world.open()


def test_a_long_flapping_project_keeps_a_short_timeline(world):
    world.project("Magpie")
    for _ in range(200):
        world.set("down", "Magpie")
        world.now += 30
        world.set("ok", "Magpie")
        world.now += 30
    assert max(len(world.kinds(i["id"])) for i in world.all()) < 60


def test_unknown_becomes_a_small_problem_when_it_lasts(world):
    world.project("Magpie")
    world.set("unknown", "Magpie", message="contract.unsure")
    world.wait(incidents.UNSURE - 10, 60)
    assert not world.open()
    world.wait(20)
    assert [i["level"] for i in world.open()] == ["minor"]


@pytest.mark.parametrize("message", incidents.NOT_YET)
def test_unfinished_setup_is_no_problem(world, message):
    world.project("Magpie")
    world.set("unknown", "Magpie", message=message)
    world.conn.execute("UPDATE check_state SET message = ?", (message,))
    world.wait(7200, 600)
    assert not world.all()


@pytest.mark.parametrize("status, alerts, suggested, level", [
    ("down", "", {}, "urgent"), ("degraded", "", {}, "minor"), ("down", "", {"level": "minor"}, "minor"), ("degraded", "", {"level": "urgent"}, "urgent"),
    ("down", "minor", {"level": "urgent"}, "minor"), ("degraded", "urgent", {}, "urgent"), ("down", "off", {}, "off")])
def test_how_loud(world, status, alerts, suggested, level):
    world.project("Magpie", alerts=alerts, config=suggested)
    world.set(status, "Magpie")
    assert world.open()[0]["level"] == level


def test_getting_worse_gets_louder_but_never_softer(world):
    world.project("Magpie")
    world.set("degraded", "Magpie")
    world.set("down", "Magpie")
    assert world.open()[0]["level"] == "urgent"
    world.set("degraded", "Magpie")
    assert world.open()[0]["level"] == "urgent" and world.open()[0]["status"] == "degraded"


def test_pausing_ends_it(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    world.conn.execute("UPDATE projects SET state = 'paused'")
    world.wait(incidents.STEADY + 10)
    assert not world.open() and "left" in world.kinds(1)


def test_maintenance_covers_what_depends_on_it_and_ends_by_itself(world):
    for name, needs in (("Host", ()), ("Magpie", ["Host"]), ("Router", ())):
        world.project(name, needs)
    world.conn.execute("INSERT INTO maintenance (project_id, started_at, ends_at, who) VALUES (1, ?, ?, 'sam')", (T, T + 600))
    world.set("down", "Host", "Magpie", "Router")
    assert [i["name"] for i in world.open()] == ["Router"]
    world.wait(610)
    assert [i["name"] for i in world.open()] == ["Router", "Host"]  # still broken when the time was up


def test_a_clock_that_was_ahead(world):
    world.project("Magpie")
    world.now = T + 86400 * 400
    world.set("down", "Magpie")
    world.conn.execute("INSERT INTO maintenance (project_id, started_at, ends_at, who) VALUES (NULL, ?, ?, 'sam')", (world.now, world.now + 3600))
    turned_back(world.conn, T)
    assert tuple(world.conn.execute("SELECT started_at, ends_at FROM maintenance").fetchone()) == (T, T + 3600)
    for table, column in incidents.moments():
        assert not world.conn.execute(f"SELECT 1 FROM {table} WHERE {column} > ?", (T,)).fetchone(), (table, column)
    world.now = T
    world.set("ok", "Magpie")
    world.wait(300)
    [i] = world.all()
    assert i["ended_at"] >= i["started_at"]


def test_old_ones_are_cleaned_up(world):
    world.project("Magpie")
    world.set("down", "Magpie")
    world.set("ok", "Magpie")
    world.wait(200)
    incidents.tidy(world.conn, T + incidents.KEEP + 1000)
    assert not world.all() and not world.conn.execute("SELECT 1 FROM incident_events").fetchone()


def test_the_choice_lives_in_the_project_file(conn, config):
    slug = projects.create(config.project_dir, "Magpie", {}, projects.clean_check({"id": "web", "type": "web", "url": "http://127.0.0.1:1/"}), set())
    projects.edit(config.project_dir, slug, "", projects.set_values({"alerts": "minor"}))
    projects.sync(conn, config.project_dir, T)
    assert conn.execute("SELECT alerts, problem FROM projects").fetchone()[0] == "minor"
    path = config.project_dir / "magpie.toml"
    path.write_text(path.read_text().replace('"minor"', '"loud"'))
    projects.sync(conn, config.project_dir, T)
    row = conn.execute("SELECT alerts, problem FROM projects").fetchone()
    assert row["alerts"] == "minor" and "setting.alerts" in row["problem"]
