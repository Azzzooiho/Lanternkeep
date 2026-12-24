"""Contract version 1. Wrong required fields make a reply invalid. Wrong optional ones are left out, with a warning."""
from __future__ import annotations

import math
import re
from datetime import datetime
from urllib.parse import urlsplit

from app.contract import MOST_ITEMS, Invalid, Item, Metric, Problem, Report

STATUSES = ("ok", "degraded", "down", "unknown")
LEVELS = ("urgent", "minor")
LONGEST = {"id": 64, "name": 60, "label": 80, "unit": 20, "version": 40, "description": 300, "url": 500}  # others 300
# Control characters, and marks that make text run backwards or hide in it.
HIDDEN = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ufeff]+")
MISSING = object()


class _Reader:
    def __init__(self):
        self.problems: list[Problem] = []
        self.warnings: list[Problem] = []

    def bad(self, needed: bool, key: str, where: str, **args) -> None:
        (self.problems if needed else self.warnings).append(Problem(key, where, tuple(args.items())))

    def text(self, data: dict, name: str, at: str = "", needed: bool = False) -> str:
        where, value = at + name, data.get(name, MISSING)
        if value is MISSING or (value is None and not needed):
            if needed:
                self.bad(True, "missing", where)
            return ""
        if not isinstance(value, str):
            self.bad(needed, "not_text", where)
            return ""
        # Half of a broken character can't be stored or shown.
        value = HIDDEN.sub(" ", value).encode("utf-8", "replace").decode().strip()
        if needed and not value:
            self.bad(True, "empty", where)
        most = LONGEST.get(name, 300)
        if len(value) > most:
            if name == "id":  # a shortened id could be mistaken for another one
                self.bad(True, "id_long", where, n=most)
                return ""
            self.bad(False, "long", where, n=most)
            value = value[:most - 1] + "…"
        return value

    def choice(self, data: dict, name: str, allowed: tuple, at: str = "", needed: bool = False) -> str:
        value = data.get(name, MISSING)
        if value is MISSING or (value is None and not needed):
            if needed:
                self.bad(True, "missing", at + name)
            return ""
        if not isinstance(value, str) or value not in allowed:
            self.bad(needed, "choice", at + name, allowed=", ".join(allowed))
            return ""
        return value

    def number(self, data: dict, name: str, at: str = "", needed: bool = False, low: float = -math.inf) -> float | None:
        value = data.get(name, MISSING)
        if value is MISSING or (value is None and not needed):
            if needed:
                self.bad(True, "missing", at + name)
            return None
        try:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value < low:
                raise ValueError
            return float(value)
        except (ValueError, OverflowError):
            self.bad(needed, "not_number", at + name)
            return None

    def moment(self, data: dict, name: str, at: str = "") -> int | None:
        value = data.get(name)
        if value is None:
            return None
        try:
            when = datetime.fromisoformat(value)
            if when.tzinfo is None:
                raise ValueError
            return int(when.timestamp())
        except (TypeError, ValueError, OverflowError):
            self.bad(False, "not_time", at + name)
            return None

    def items(self, data: dict, name: str, needed: bool) -> list[tuple[str, dict]]:
        value = data.get(name)
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
            self.bad(needed, "not_list", name)
            return []
        if len(value) > MOST_ITEMS:
            self.bad(needed, "too_many", name, n=MOST_ITEMS)
            return [] if needed else [(f"{name}[{i}].", v) for i, v in enumerate(value[:MOST_ITEMS])]
        return [(f"{name}[{i}].", v) for i, v in enumerate(value)]

    def once(self, found: list, item_id: str, at: str) -> None:
        if item_id and any(f.id == item_id for f in found):
            self.bad(True, "twice", f"{at}id", name=item_id)


def web_address(value: str) -> bool:
    try:
        parts = urlsplit(value)
        return parts.scheme in ("http", "https") and bool(parts.hostname) and parts.username is None and not re.search(r"[\s\\]", value) \
            and parts.port != 0
    except ValueError:
        return False


def read(data: dict) -> Report:
    r = _Reader()
    project_id, name = r.text(data, "id", needed=True), r.text(data, "name", needed=True)
    status = r.choice(data, "status", STATUSES, needed=True)
    checks: list[Item] = []
    for at, item in r.items(data, "checks", True):
        check_id = r.text(item, "id", at, True)
        r.once(checks, check_id, at)
        length = r.number(item, "valid_for", at, low=1)
        checks.append(Item(
            check_id, r.text(item, "label", at, True), r.choice(item, "status", STATUSES, at, True), r.text(item, "message", at),
            r.text(item, "affects", at), r.text(item, "try", at), r.moment(item, "checked_at", at),
            int(min(length, 10**9)) if length else None, r.choice(item, "level", LEVELS, at)))
        if length and item.get("checked_at") is None:
            r.bad(False, "needs_checked_at", f"{at}valid_for")
    metrics: list[Metric] = []
    for at, item in r.items(data, "metrics", True):
        metric_id = r.text(item, "id", at, True)
        r.once(metrics, metric_id, at)
        label, value = r.text(item, "label", at, True), r.number(item, "value", at, True)
        high = r.number(item, "max", at, low=0)
        metrics.append(Metric(metric_id, label, value or 0.0, r.text(item, "unit", at), high or None))
    links: list[tuple[str, str]] = []
    for at, item in r.items(data, "links", False)[:10]:
        url, label = item.get("url"), r.text(item, "label", at)
        if not isinstance(url, str) or len(url) > LONGEST["url"] or not web_address(url):
            r.bad(False, "not_address", f"{at}url")
        elif not label:
            r.bad(False, "missing", f"{at}label")
        else:
            links.append((label, url))
    look = data.get("look")
    if look is not None and not isinstance(look, dict):
        r.bad(False, "not_object_part", "look")
    look = look if isinstance(look, dict) else {}
    building, colour = r.text(look, "building", "look."), r.text(look, "colour", "look.")
    if colour and not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
        r.bad(False, "not_colour", "look.colour")
        colour = ""
    if building and not re.fullmatch(r"[a-z][a-z-]{0,29}", building):
        r.bad(False, "not_building", "look.building")
        building = ""
    if status == "ok" and any(c.status in ("degraded", "down") for c in checks):
        r.bad(False, "too_rosy", "status")
    found = Report(project_id, name, status, r.text(data, "summary"), r.text(data, "description"), r.text(data, "version"),
                   r.moment(data, "generated_at"), tuple(links), tuple(checks), tuple(metrics), building, colour.lower(), tuple(r.warnings))
    if r.problems:
        raise Invalid(r.problems)
    return found
