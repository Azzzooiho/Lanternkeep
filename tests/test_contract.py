"""The contract: saved replies that must work forever, and everything that can be wrong with one."""
import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from app import contract
from app.contract import Invalid
from app.web import text

ROOT = Path(__file__).parent.parent
SCHEMA = json.loads((ROOT / "app/contract/v1.schema.json").read_text())
SMALL = {"contract": 1, "id": "a", "name": "A", "status": "ok"}
SAMPLES = sorted((Path(__file__).parent / "contract").glob("*/*.json"))


def read(**more):
    return contract.read(json.dumps({**SMALL, **more}).encode())


def problems(raw) -> list[str]:
    with pytest.raises(Invalid) as found:
        contract.read(raw if isinstance(raw, bytes) else json.dumps(raw).encode())
    return [f"{p.key} {p.where}".strip() for p in found.value.problems]


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_old_replies_keep_working(path):
    """Never change these files. A project that was written for them must work with every later version."""
    report = contract.read(path.read_bytes())
    assert report.id and report.name and not report.warnings
    jsonschema.validate(json.loads(path.read_text()), SCHEMA)


def test_what_is_read():
    report = contract.read((ROOT / "tests/contract/v1/everything.json").read_bytes())
    docker, backup = report.checks
    assert (docker.message, docker.affects, docker.hint, docker.valid_for, docker.level) == ("Version 27", "No game server can run", "Restart Docker", 300, "urgent")
    assert report.generated_at - docker.checked_at == 30 and backup.status == "unknown" and backup.checked_at is None
    assert [(m.value, m.high, m.unit) for m in report.metrics] == [(40.5, 100, "GB"), (0, None, ""), (-3.25, None, "°C")]
    assert (report.building, report.colour) == ("forge", "#c0552b") and report.links[0] == ("Open Hearthkeep", "https://192.168.1.20:8443/")


@pytest.mark.parametrize("raw, wanted", [
    (b"", ["not_json_line"]), (b"<html>", ["not_json_line"]), (b"\xff\xfe", ["not_json"]), (b"[]", ["not_object"]), (b"[" * 60000, ["not_json"]),
    (b'{"contract": 1, "id": "a", "name": "A", "status": "ok", "metrics": [{"id": "x", "label": "X", "value": NaN}]}', ["not_json"]),
    (b" " * 70000, ["too_big"]), ({}, ["no_version contract"]), ({**SMALL, "contract": True}, ["no_version contract"]), ({**SMALL, "contract": "1"}, ["no_version contract"]),
    ({**SMALL, "contract": 2}, ["newer contract"]), ({**SMALL, "contract": 10**300}, ["newer contract"]), ({**SMALL, "contract": 0}, ["no_version contract"]),
    ({"contract": 1}, ["missing id", "missing name", "missing status"]), ({**SMALL, "status": "fine"}, ["choice status"]), ({**SMALL, "status": []}, ["choice status"]),
    ({**SMALL, "name": 5}, ["not_text name"]), ({**SMALL, "name": " \u202e "}, ["empty name"]), ({**SMALL, "id": "x" * 65}, ["id_long id"]),
    ({**SMALL, "checks": {}}, ["not_list checks"]), ({**SMALL, "checks": [1]}, ["not_list checks"]),
    ({**SMALL, "checks": [{"id": "a", "label": "A", "status": "ok"}] * 51}, ["too_many checks"]),
    ({**SMALL, "checks": [{"id": "a", "label": "A", "status": "ok"}] * 2}, ["twice checks[1].id"]),
    ({**SMALL, "checks": [{"id": "a"}]}, ["missing checks[0].label", "missing checks[0].status"]),
    ({**SMALL, "metrics": [{"id": "a", "label": "A", "value": "5"}]}, ["not_number metrics[0].value"]),
    ({**SMALL, "metrics": [{"id": "a", "label": "A", "value": True}]}, ["not_number metrics[0].value"]),
    ({**SMALL, "metrics": [{"id": "a", "label": "A", "value": 10**400}]}, ["not_number metrics[0].value"])])
def test_unusable_replies_are_explained(raw, wanted):
    assert problems(raw) == wanted
    with pytest.raises(Invalid) as found:
        contract.read(raw if isinstance(raw, bytes) else json.dumps(raw).encode())
    for problem in found.value.problems:
        words = text.t(f"contract.bad.{problem.key}", **problem.as_args())
        assert "{" not in words and "contract.bad" not in words


@pytest.mark.parametrize("more, wanted", [
    ({"summary": 5}, "not_text summary"), ({"summary": "x" * 400}, "long summary"), ({"generated_at": "yesterday"}, "not_time generated_at"),
    ({"generated_at": "2026-12-24T16:00:00"}, "not_time generated_at"), ({"generated_at": 5}, "not_time generated_at"), ({"look": "red"}, "not_object_part look"),
    ({"look": {"colour": "red"}}, "not_colour look.colour"), ({"look": {"building": "../x"}}, "not_building look.building"), ({"links": "x"}, "not_list links"),
    ({"links": [{"label": "x", "url": "javascript:alert(1)"}]}, "not_address links[0].url"), ({"links": [{"label": "x", "url": "http://a:b@c/"}]}, "not_address links[0].url"),
    ({"links": [{"label": "x", "url": "http://[bad"}]}, "not_address links[0].url"), ({"links": [{"url": "http://c/"}]}, "missing links[0].label"),
    ({"checks": [{"id": "a", "label": "A", "status": "down"}]}, "too_rosy status"),
    ({"checks": [{"id": "a", "label": "A", "status": "ok", "valid_for": 60}]}, "needs_checked_at checks[0].valid_for"),
    ({"checks": [{"id": "a", "label": "A", "status": "ok", "level": "panic"}]}, "choice checks[0].level")])
def test_wrong_extras_are_left_out(more, wanted):
    report = read(**more)
    assert [f"{p.key} {p.where}" for p in report.warnings] == [wanted]
    assert text.has(f"contract.bad.{wanted.split()[0]}") and len(report.summary) <= 300 and all(u.startswith("http") for _, u in report.links)


def test_nulls_and_unknown_fields_are_fine():
    report = read(summary=None, checks=None, metrics=None, links=None, look=None, generated_at=None, nonsense={"a": [1]})
    assert not report.warnings and not report.checks


def test_hidden_marks_are_removed():
    assert read(name="A\u202eB\x00C\nD").name == "A B C D"
    assert contract.read(b'{"contract":1,"id":"a","status":"ok","name":"x\\ud800"}').name == "x?"


def test_tester_command(tmp_path):
    def run(raw: bytes):
        return subprocess.run([sys.executable, "-m", "app", "test-contract", "-"], input=raw, capture_output=True, cwd=ROOT,
                              env={"APP_DATA_DIR": str(tmp_path), "PATH": "/usr/bin"}, timeout=30)
    good, almost, bad = (run(json.dumps({**SMALL, **m}).encode()) for m in ({}, {"summary": 5}, {"status": "fine"}))
    assert good.returncode == 0 and b"is right" in good.stdout and not list(tmp_path.iterdir())
    assert almost.returncode == 0 and "“summary” must be text" in almost.stdout.decode()
    assert bad.returncode == 1 and "“status” must be one of these: ok, degraded, down, unknown" in bad.stdout.decode()
