"""The project contract: what a project may say about itself. Each version has its own reader, kept forever.

Pure reading: no network, no database, no wording. Problems are locale keys with values.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

PATH = "/.well-known/homelab-status.json"
MOST_BYTES = 64 * 1024
MOST_ITEMS = 50


@dataclass(frozen=True)
class Problem:
    key: str           # locale key, below "contract.bad."
    where: str = ""    # such as checks[0].status
    args: tuple = ()   # pairs, so it can be compared

    def as_args(self) -> dict:
        return {"where": self.where, **dict(self.args)}


class Invalid(ValueError):
    """The reply can't be trusted. Lists everything that is wrong, not just the first thing."""

    def __init__(self, problems: list[Problem]):
        super().__init__("; ".join(f"{p.where}: {p.key}" for p in problems))
        self.problems = problems


@dataclass(frozen=True)
class Item:
    id: str
    label: str
    status: str
    message: str = ""
    affects: str = ""
    hint: str = ""                 # "try" in the contract
    checked_at: int | None = None
    valid_for: int | None = None
    level: str = ""
    key: str = ""                  # for our own checks: a locale key instead of a message, with its values
    args: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Metric:
    id: str
    label: str
    value: float
    unit: str = ""
    high: float | None = None


@dataclass(frozen=True)
class Report:
    id: str
    name: str
    status: str
    summary: str = ""
    description: str = ""
    version: str = ""
    generated_at: int | None = None
    links: tuple[tuple[str, str], ...] = ()   # label, address
    checks: tuple[Item, ...] = ()
    metrics: tuple[Metric, ...] = ()
    building: str = ""
    colour: str = ""
    warnings: tuple[Problem, ...] = ()        # ignored parts, for the tester


def _no_constant(name: str):
    raise ValueError(name)  # NaN and Infinity aren't JSON


def read(raw: bytes) -> Report:
    """A Report, or Invalid."""
    from app.contract import v1
    readers = {1: v1.read}
    if len(raw) > MOST_BYTES:
        raise Invalid([Problem("too_big", args=(("n", MOST_BYTES // 1024),))])
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_constant=_no_constant)
    except (ValueError, RecursionError) as exc:
        line = getattr(exc, "lineno", None)
        raise Invalid([Problem("not_json_line", args=(("line", line),)) if line else Problem("not_json")]) from None
    if not isinstance(data, dict):
        raise Invalid([Problem("not_object")])
    version = data.get("contract")
    if type(version) is not int:
        raise Invalid([Problem("no_version", "contract")])
    if version not in readers:
        raise Invalid([Problem("newer" if version > max(readers) else "no_version", "contract", (("n", version),) if abs(version) < 10**6 else (("n", "?"),))])
    return readers[version](data)
