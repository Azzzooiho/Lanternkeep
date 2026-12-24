import sqlite3

import pytest

from app import db, projects
from app.checks.base import Result
from app.engine import checker, history, status

FILE = b'name = "Demo"\n[[checks]]\nid = "web"\ntype = "web"\nurl = "http://demo.lan/"\n'
OK, DOWN, SLOW = Result("ok", "web.ok", {"n": 5}), Result("down", "web.refused"), Result("degraded", "web.slow", {"n": 4})


@pytest.fixture
def check(conn, config):
    (config.project_dir / "demo.toml").write_bytes(FILE)
    projects.sync(conn, config.project_dir, 100)
    return conn.execute("SELECT id FROM checks").fetchone()[0]


def state(conn, now, every=60):
    row = conn.execute("SELECT * FROM check_state").fetchone()
    return status.shown(row, now, every)


def changes(conn):
    return [tuple(r) for r in conn.execute("SELECT at, status FROM status_changes ORDER BY id")]


def test_a_failure_needs_a_second_try(conn, check):
    status.settle(conn, check, OK, 100)
    assert status.settle(conn, check, DOWN, 160) == status.Settled(False, True)
    now = state(conn, 161)
    assert now.status == "ok" and now.trying_again
    assert status.settle(conn, check, DOWN, 170).changed
    assert state(conn, 171).status == "down" and state(conn, 171).last_good == 100
    assert changes(conn) == [(100, "ok"), (170, "down")]


def test_one_hiccup_is_forgotten(conn, check):
    for at, result in ((100, OK), (160, DOWN), (170, OK), (230, DOWN), (240, OK)):
        status.settle(conn, check, result, at)
    assert state(conn, 241).status == "ok" and changes(conn) == [(100, "ok")]


def test_recovery_and_change_of_kind(conn, check):
    for at, result in ((100, DOWN), (110, DOWN), (170, OK)):
        status.settle(conn, check, result, at)
    assert state(conn, 171).status == "down"
    status.settle(conn, check, OK, 180)
    status.settle(conn, check, SLOW, 240)
    status.settle(conn, check, DOWN, 250)  # both say "not ok any more", the last one says what
    assert changes(conn) == [(110, "down"), (180, "ok"), (250, "down")]


def test_first_failure_is_not_shown_as_anything_but_unknown(conn, check):
    status.settle(conn, check, DOWN, 100)
    assert state(conn, 101).status == "unknown" and state(conn, 101).message == "check.waiting"


def test_old_results_turn_unknown(conn, check):
    status.settle(conn, check, OK, 1000)
    assert state(conn, 1100).status == "ok"
    late = state(conn, 1000 + 181)
    assert (late.status, late.message, late.last_good) == ("unknown", "check.stale", 1000)
    assert state(conn, 500).status == "unknown"  # a result from the future is no proof either


def test_worst():
    assert status.worst(["ok", "unknown", "degraded"]) == "degraded" and status.worst(["ok", "unknown"]) == "unknown"
    assert status.worst([]) == "unknown"


def gaps(conn):
    return [tuple(r) for r in conn.execute("SELECT started_at, ended_at, cause FROM own_gaps ORDER BY id")]


def test_gaps_are_recorded(conn):
    checker.note_time(conn, 1000, True)
    checker.note_time(conn, 1030)
    checker.note_time(conn, 5000, True)
    db.put_setting(conn, "stopped", "1")
    checker.note_time(conn, 5020, True)
    checker.note_time(conn, 9000)
    assert gaps(conn) == [(1030, 5000, "cut_off"), (5000, 5020, "stopped"), (5020, 9000, "asleep")]


def test_clock_that_was_ahead(conn, check):
    ahead = 10_000_000
    checker.note_time(conn, ahead, True)
    status.settle(conn, check, OK, ahead)
    history.record(conn, check, ahead, {"response": (5, "ms")})
    history.tidy(conn, ahead)
    checker.note_time(conn, 5_000_000)
    assert gaps(conn)[-1] == (5_000_000, 5_000_000, "clock")
    assert conn.execute("SELECT max(at) FROM status_changes").fetchone()[0] == 5_000_000
    assert conn.execute("SELECT max(at) FROM points").fetchone()[0] is None
    status.settle(conn, check, OK, 5_000_060)
    assert state(conn, 5_000_061).status == "ok"
    history.record(conn, check, 5_000_100, {"response": (7, "ms")})
    history.tidy(conn, 5_004_000)
    assert conn.execute("SELECT count(*) FROM points_hour").fetchone()[0] == 1


def test_summaries_match_the_details(conn, check):
    start = 1_000_000 * 86400 // 86400
    start -= start % 86400
    for minute in range(3 * 1440):
        history.record(conn, check, start + minute * 60, {"response": (minute % 60, "ms")})
        if minute % 180 == 0:
            history.tidy(conn, start + minute * 60)
    end = start + 3 * 86400
    history.tidy(conn, end)
    history.tidy(conn, end)
    assert conn.execute("SELECT count(*), sum(n), min(low), max(high), sum(total) FROM points_hour").fetchone()[:] == (72, 4320, 0, 59, 72 * 1770)
    assert conn.execute("SELECT count(*), sum(n) FROM points_day").fetchone()[:] == (3, 4320)
    assert conn.execute("SELECT min(at) FROM points").fetchone()[0] >= end - history.KEEP_POINTS


def test_a_crash_halfway_changes_nothing(conn, check, config):
    other = db.connect(config.db_path)
    other.execute("BEGIN IMMEDIATE")
    status.settle(other, check, OK, 100)
    other.close()  # the process dies before COMMIT
    assert conn.execute("SELECT count(*) FROM check_state").fetchone()[0] == 0
    with pytest.raises(sqlite3.IntegrityError), db.transaction(conn):
        status.settle(conn, check, OK, 100)
        conn.execute("INSERT INTO check_state (check_id, since) VALUES (999, 1)")
    assert changes(conn) == []
