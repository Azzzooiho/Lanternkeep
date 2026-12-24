"""Simple line charts, drawn as SVG on the server. One line, one scale, and a table with the same numbers."""
from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import dataclass

from app.engine import history
from app.web import text

WIDTH, HEIGHT, LEFT, BOTTOM, TOP, RIGHT = 640, 190, 52, 24, 10, 12
DAYS = (1, 7, 30, 365)


@dataclass(frozen=True)
class Chart:
    title: str
    unit: str
    lines: list[str]                              # path data, one for every stretch without a gap
    dots: list[tuple[float, float]]               # single moments between two gaps
    across: list[tuple[float, str]]               # grid lines: height and label
    along: list[tuple[float, str]]                # moments: place and label
    points: list[tuple[float, float, str, str]]   # x, y, when and value, for reading along with a finger or mouse
    rows: list[tuple[str, str, str, str]]         # period, lowest, average, highest
    now: str
    words: str                                    # the chart in one sentence


def _series(conn: sqlite3.Connection, series_id: int, now: int, days: int) -> tuple[list[tuple[int, float, float, float]], int]:
    """Moment, average, lowest and highest, and how far apart they normally are."""
    since = now - days * history.DAY
    if days <= 2:
        found = [(r[0], r[1], r[1], r[1]) for r in conn.execute("SELECT at, value FROM points WHERE series_id = ? AND at > ? ORDER BY at", (series_id, since))]
        size = 300 if days > 1 else 240
        steps = sorted(b[0] - a[0] for a, b in zip(found, found[1:]))
        size = max(size, steps[len(steps) // 2] if steps else 0)
    else:
        table, size = ("points_hour", history.HOUR) if days <= 31 else ("points_day", history.DAY)
        found = [(r[0] + size // 2, r[1], r[2], r[3]) for r in conn.execute(f"SELECT at, total / n, low, high FROM {table} WHERE series_id = ? AND at > ? ORDER BY at", (series_id, since))]
        if days > 7 and days <= 31:
            size = 3 * history.HOUR
    # Never more moments than the picture has room for.
    groups: dict[int, list] = {}
    for p in found:
        groups.setdefault(p[0] // size, []).append(p)
    return [(sum(p[0] for p in g) // len(g), sum(p[1] for p in g) / len(g), min(p[2] for p in g), max(p[3] for p in g)) for _, g in sorted(groups.items())], size


def _nice(top: float) -> float:
    """A round step that divides the height into about four."""
    rough = max(top, 1e-9) / 4
    size = 10 ** math.floor(math.log10(rough))
    return next(size * f for f in (1, 2, 2.5, 5, 10) if size * f >= rough)


def _moment(at: int, days: int) -> str:
    when = time.localtime(at)
    clock = f"{when.tm_hour:02}:{when.tm_min:02}"
    return clock if days == 1 else text.t("chart.day", day=when.tm_mday, month=text.t(f"month.{when.tm_mon}")[:3]) + (f" {clock}" if days == 7 else "")


def draw(conn: sqlite3.Connection, series: sqlite3.Row, title: str, now: int, days: int = 1, high: float | None = None) -> Chart | None:
    found, step = _series(conn, series["id"], now, days)
    if not found:
        return None
    top = max(p[1] for p in found)
    grid = _nice(high if high and series["unit"] == "%" else max(top * 1.05, 1))
    top = max(high if high and series["unit"] == "%" else math.ceil(max(top, 1) / grid - 1e-9) * grid, grid)
    since = now - days * history.DAY

    def x(at: int) -> float:
        return round(LEFT + (at - since) / (now - since) * (WIDTH - LEFT - RIGHT), 1)

    def y(value: float) -> float:
        return round(TOP + (1 - max(0.0, min(value, top)) / top) * (HEIGHT - TOP - BOTTOM), 1)
    parts: list[list] = []
    for p in found:
        if parts and p[0] - parts[-1][-1][0] <= step * 3:
            parts[-1].append(p)
        else:
            parts.append([p])  # nothing is drawn where nothing was measured
    unit = series["unit"]

    def told(value: float) -> str:
        return f"{text.amount(round(value, 2 if abs(value) < 10 else 1))}{' ' + unit if unit else ''}"
    values = [p[1] for p in found]
    rows, size = [], {1: 6 * history.HOUR, 7: history.DAY, 30: 5 * history.DAY, 365: 60 * history.DAY}.get(days, history.DAY)
    for start in range(since, now, size):
        inside = [p for p in found if start < p[0] <= start + size]
        if inside:
            rows.append((f"{_moment(start, days)} – {_moment(min(now, start + size), days)}", told(min(p[2] for p in inside)),
                         told(sum(p[1] for p in inside) / len(inside)), told(max(p[3] for p in inside))))
    return Chart(
        title, unit, ["M" + "L".join(f"{x(p[0])} {y(p[1])}" for p in part) for part in parts if len(part) > 1],
        [(x(part[0][0]), y(part[0][1])) for part in parts if len(part) == 1],
        [(y(grid * i), text.amount(round(grid * i, 6))) for i in range(int(top / grid + 1e-6) + 1)],
        [(x(at), _moment(at, days)) for at in (since + (now - since) * i // 4 for i in range(1, 4))],
        [(x(p[0]), y(p[1]), text.exact(p[0]), told(p[1])) for p in found], rows, told(found[-1][1]),
        text.t("chart.words", title=title, low=told(min(values)), high=told(max(values)), last=told(found[-1][1])))


def charts_of(conn: sqlite3.Connection, check_id: int, now: int, days: int = 1, only: tuple[str, ...] = (), most: int = 60) -> list[Chart]:
    """A chart for every number of a check."""
    labels = {f"m:{m['key']}": (m["label"], m["high"], m["position"]) for m in conn.execute("SELECT * FROM metrics WHERE check_id = ?", (check_id,))}
    all_ = conn.execute("SELECT * FROM series WHERE check_id = ?", (check_id,)).fetchall()
    direct, found = {s["key"] for s in all_ if not s["key"].startswith("m:")}, []
    for s in sorted(all_, key=lambda s: (s["key"].startswith("m:"), labels.get(s["key"], ("", None, 0))[2], s["key"])):
        key = s["key"].removeprefix("m:")
        if only and key not in only or s["key"].startswith("m:") and (key in direct or s["key"] not in labels):
            continue
        label, high, _ = labels.get(s["key"], (text.t(f"series.{key}"), None, 0))
        if one := draw(conn, s, label, now, days, high):
            found.append(one)
    return found[:most]
