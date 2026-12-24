"""The drawing of the settlement, the choice of a building, wall mode, and the sentences about problems."""
import json
import re
import time
import tomllib

import pytest

from app import db, projects, scene
from app.scene import valley
from app.web import story, view


def house(place, name="Magpie", status="ok", **more):
    return scene.House(**{"place": place, "name": name, "url": f"/projects/p{place}", "label": f"{name}: {status}", "status": status,
                          **dict(zip(("kind", "hue", "strength"), scene.looks(place, "", ""))), **more})


def write(config, conn, slug, more="", at=None):
    config.project_dir.mkdir(exist_ok=True)
    (config.project_dir / f"{slug}.toml").write_text(f'name = "{slug}"\n{more}\n[[checks]]\nid = "web"\ntype = "web"\nurl = "http://127.0.0.1:9/"\n')
    projects.sync(conn, config.project_dir, at or int(time.time()))


def places(conn):
    return dict(conn.execute("SELECT slug, place FROM projects").fetchall())


def become(conn, slug, status, message, args=None, good=None, since=300):
    now = int(time.time())
    conn.execute("INSERT OR REPLACE INTO check_state (check_id, status, message, args, last_run, since, last_good) "
                 "SELECT c.id, ?, ?, ?, ?, ?, ? FROM checks c JOIN projects p ON p.id = c.project_id WHERE p.slug = ?",
                 (status, message, json.dumps(args or {}), now, now - since, good, slug))


@pytest.fixture
def data(signed_in, config):
    conn = db.connect(config.db_path)
    yield conn
    conn.close()


# --- the drawing ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("shape", list(valley.SHAPES))
def test_nobody_ever_moves_house_when_the_village_grows(shape):
    before = ()
    for most in range(0, 120):
        spots, columns, rows = valley.cells(shape, most)
        assert len(set(spots)) == len(spots) > most and spots[:len(before)] == before
        assert all(abs(c) <= columns // 2 and r < rows for c, r in spots)
        before = spots


@pytest.mark.parametrize("n", [0, 1, 3, 30, 100])
def test_every_project_is_one_building(n):
    for shape in valley.SHAPES:
        drawn = scene.draw(tuple(house(i, f"Project {i}") for i in range(n)), shape)
        assert drawn.count('<a class="b"') == n and "nan" not in drawn


def test_every_status_looks_different_even_without_colour_or_motion():
    drawn = {s: scene.house("inn", 20, 30, s) for s in ("ok", "degraded", "down", "unknown", "paused")}
    assert len(set(drawn.values())) == 5
    assert "flick" in drawn["degraded"] and "fog" in drawn["unknown"] and not any(x in drawn["down"] for x in ("flick", "fog", "pool"))
    signs = [scene.mark_of(s) for s in drawn]
    assert len(set(signs)) == 5
    for status in drawn:
        assert scene.draw((house(0, status=status),), "desk").count('class="sign"') == (status != "ok")


def test_neighbours_get_different_buildings_and_unknown_choices_fall_back():
    kinds = [scene.looks(i, "", "")[0] for i in range(9)]
    assert len(set(kinds)) == 9
    assert scene.looks(4, "space-station", "#nothex") == scene.looks(4, "", "")
    assert scene.looks(4, "mill", "#0000ff")[:2] == ("mill", 240)


def test_a_hostile_name_stays_text():
    bad = '"><script>alert(1)</script>&'
    drawn = scene.draw((house(0, bad, label=bad),), "desk")
    assert "<script" not in drawn and "&lt;script" in drawn


def test_long_names_are_shortened():
    assert valley.lines_of("Home Assistant", 10) == ["Home", "Assistant"]
    assert valley.lines_of("Donaudampfschifffahrt", 10) == ["Donaudamp…"]
    assert all(len(x) <= 10 for x in valley.lines_of("a very long name with many words", 10)) and len(valley.lines_of("a b c d e f g h i j k l m n o p", 10)) == 2


# --- places --------------------------------------------------------------------------------------------


def test_places_stay_and_a_newcomer_takes_a_free_one(conn, config):
    for slug in ("c", "a", "b"):
        write(config, conn, slug)
    assert places(conn) == {"c": 0, "a": 1, "b": 2}
    write(config, conn, "a", 'description = "changed"')
    assert places(conn) == {"c": 0, "a": 1, "b": 2}
    write(config, conn, "a", 'state = "archived"')
    write(config, conn, "d")
    assert places(conn) == {"c": 0, "a": None, "b": 2, "d": 1}
    write(config, conn, "a")
    write(config, conn, "b", 'state = "paused"')
    assert places(conn) == {"c": 0, "a": 3, "b": 2, "d": 1}
    (config.project_dir / "c.toml").unlink()
    projects.sync(conn, config.project_dir, 1)
    assert places(conn)["c"] is None


def test_a_file_with_a_mistake_still_gets_a_place(conn, config):
    config.project_dir.mkdir(exist_ok=True)
    (config.project_dir / "odd.toml").write_text("name = ")
    projects.sync(conn, config.project_dir, 1)
    assert places(conn) == {"odd": 0}


# --- choosing a building -------------------------------------------------------------------------------


def test_the_owner_decides_before_the_project_and_the_project_before_chance(data, signed_in, config):
    write(config, data, "magpie")
    look = lambda: view.overview(data, int(time.time()), "name")[0].look  # noqa: E731
    assert look() == ("", "")
    check = data.execute("SELECT id FROM checks").fetchone()[0]
    data.execute("INSERT INTO reports (check_id, at, version, description, summary, links, building, colour) VALUES (?, 1, '', '', '', '[]', 'barn', '#8a5a2b')", (check,))
    assert look() == ("barn", "#8a5a2b")
    page = signed_in.get("/projects/magpie/edit").text
    assert page.count('name="building"') == len(scene.KINDS) + 1 and "Windmill" in page
    form = {"name": "Magpie", "building": "mill", "colour": "#3d74b8", "alerts": ""}
    assert signed_in.post("/projects/magpie/edit", data=form).url.path == "/projects/magpie"
    assert look() == ("mill", "#3d74b8")
    saved = tomllib.loads((config.project_dir / "magpie.toml").read_text())
    assert (saved["building"], saved["colour"]) == ("mill", "#3d74b8")
    signed_in.post("/projects/magpie/edit", data={**form, "building": "", "colour": ""})
    assert look() == ("barn", "#8a5a2b") and "building" not in (config.project_dir / "magpie.toml").read_text()


def test_a_wrong_building_is_explained(data, signed_in, config):
    write(config, data, "magpie")
    reply = signed_in.post("/projects/magpie/edit", data={"name": "Magpie", "building": "castle"})
    assert reply.status_code == 400 and "one of these buildings" in reply.text
    write(config, data, "magpie", 'colour = "blue"')
    assert "#d9822b" in signed_in.get("/projects/magpie").text and places(data) == {"magpie": 0}


def test_an_own_colour_from_the_file_survives_the_form(data, signed_in, config):
    write(config, data, "magpie", 'colour = "#A1B2C3"\nbuilding = "inn"')
    page = signed_in.get("/projects/magpie/edit").text
    assert re.search(r'value="#a1b2c3" selected', page) and re.search(r'value="inn" checked', page)


def test_an_archived_project_keeps_its_building(data, signed_in, config):
    write(config, data, "magpie", 'building = "inn"')
    (config.project_dir / "magpie.toml").unlink()
    projects.sync(data, config.project_dir, 5)
    signed_in.post("/projects/magpie/state", data={"state": "active"})
    assert 'building = "inn"' in (config.project_dir / "magpie.toml").read_text()


# --- home and wall -------------------------------------------------------------------------------------


def test_the_drawing_is_only_sent_again_when_it_changed(data, signed_in, config):
    write(config, data, "magpie")
    become(data, "magpie", "ok", "web.ok", {"n": 3})
    home = signed_in.get("/").text
    mark = re.search(r'id="scene-seen" name="scene" value="(\w+)"', home)[1]
    assert home.count("<svg class=\"v-") == 2 and "Everything is fine" in home
    same = signed_in.get("/list", params={"sort": "status", "scene": mark}).text
    assert 'id="scene"' not in same and 'id="sky" hx-swap-oob' in same
    become(data, "magpie", "down", "web.refused")
    other = signed_in.get("/list", params={"scene": mark}).text
    assert 'id="scene" hx-swap-oob="true"' in other and "Magpie: Down".lower() in other.lower()


def test_the_list_alone_says_everything(data, signed_in, config):
    write(config, data, "magpie")
    become(data, "magpie", "down", "web.refused", good=int(time.time()) - 320)
    page = re.sub(r'<div id="scene">.*?</div>', "", signed_in.get("/").text, flags=re.S)
    for words in ("magpie needs attention", "magpie stopped answering 5 minutes ago.", "Stopped answering 5 minutes ago.", "What to try", "Down"):
        assert words in page


def test_an_empty_homelab_still_has_its_tower(signed_in):
    page = signed_in.get("/").text
    assert "Nothing is being watched yet" in page and 'class="beam"' in page and "Wall mode" not in page.split("</header>", 1)[1]


def test_wall_mode_has_no_controls_and_needs_the_account(data, signed_in, config):
    write(config, data, "magpie")
    become(data, "magpie", "down", "web.refused")
    for path in ("/wall", "/wall/live"):
        page = signed_in.get(path).text
        assert "magpie stopped answering" in page and not re.search(r"<(button|form|nav|select)\b", page)
        assert not re.search(r'<a (?!class="skip")', page)
    signed_in.cookies.clear()
    assert signed_in.get("/wall").url.path == "/login"


# --- sentences ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("status, message, args, first", [
    ("down", "port.closed", {"n": 25565}, "Magpie stopped answering 5 minutes ago."),
    ("down", "service.failed", {}, "Magpie went down 5 minutes ago."),
    ("degraded", "web.slow", {"n": 4}, "Magpie started having problems 5 minutes ago."),
    ("unknown", "dns.silent", {}, "Magpie can't be checked right now. It was last fine 6 minutes ago.")])
def test_a_problem_is_told_as_a_sentence(data, config, status, message, args, first):
    write(config, data, "magpie")
    data.execute("UPDATE checks SET affects = 'New deals may be missed'")
    become(data, "magpie", status, message, args, good=int(time.time()) - 370)
    told = story.story(view.overview(data, int(time.time()), "name")[0], "Magpie")
    assert told[0] == first and (told[-1] == "New deals may be missed.") == (status != "unknown")
    assert story.advice(view.overview(data, int(time.time()), "name")[0])
    row = story.story(view.overview(data, int(time.time()), "name")[0])
    assert "Magpie" not in row[0] and "{" not in " ".join(row)


def test_a_check_that_never_ran_has_no_made_up_past(data, config):
    write(config, data, "magpie")
    p = view.overview(data, int(time.time()), "name")[0]
    assert "last fine" not in " ".join(story.story(p, "Magpie"))
