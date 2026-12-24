"""The Valley: terraces of buildings with the lantern tower on the hill behind them.

Every place has a fixed spot in the landscape. When more projects come, the view zooms out, and nobody moves house.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from itertools import count

from app.scene.buildings import height, house, ld

WIDE, DEEP = 112, 142  # between two buildings, and between two terraces


@dataclass(frozen=True)
class House:
    place: int
    name: str
    url: str
    label: str      # what a screen reader or a pointer hears: name and status
    status: str
    kind: str
    hue: int
    strength: int


@dataclass(frozen=True)
class Shape:
    """How the landscape is cut out for one kind of screen."""
    stages: tuple[tuple[int, int], ...]  # columns and rows, growing
    grow: tuple[int, int]                # what follows after the last one
    sky: float                           # height of the sky, as a part of the width
    flat: float                          # the widest it may get, width divided by height
    steep: float                         # the narrowest
    pixels: int                          # about how wide it is shown
    text: int                            # wanted size of the names, in those pixels


SHAPES = {
    "phone": Shape(((3, 1), (3, 2), (5, 2), (5, 3), (5, 4), (5, 5), (5, 6)), (0, 1), .32, 1.2, 0, 370, 13),
    "desk": Shape(((3, 1), (5, 1), (5, 2), (7, 2), (7, 3), (7, 4), (9, 4)), (2, 1), .3, 1.4, 1.0, 700, 14),
    "tall": Shape(((3, 1), (5, 1), (5, 2), (5, 3), (7, 3), (7, 4), (7, 5)), (2, 1), .5, .72, .72, 800, 18),  # the wall, upright
    "wall": Shape(((5, 1), (7, 1), (7, 2), (9, 2), (9, 3), (11, 3), (13, 3)), (2, 1), .3, 1.6, 1.6, 1500, 20),
}
LAND = (("#83a37f", "#1f4a4b"), ("#739968", "#1a4244"), ("#658d62", "#163a3d"), ("#578159", "#123235"), ("#4b7551", "#0f2b2e"), ("#416a4a", "#0c2528"))


def rnd(n: float) -> float:
    x = math.sin(n * 127.1 + 311.7) * 43758.5453
    return x - math.floor(x)


@lru_cache(maxsize=32)
def cells(shape: str, most: int) -> tuple[tuple[tuple[int, int], ...], int, int]:
    """The spot (column from the middle, row) of every place up to `most`, and how many columns and rows are in view."""
    s, spots, seen = SHAPES[shape], [], set()
    columns, rows = 0, 0
    for step in count():
        columns, rows = s.stages[step] if step < len(s.stages) else (columns + s.grow[0], rows + s.grow[1])
        for r in range(rows):
            for c in sorted(range(-(columns // 2), columns // 2 + 1), key=lambda c: (abs(c), c)):
                if (c, r) not in seen:
                    seen.add((c, r))
                    spots.append((c, r))
        if len(spots) > most:
            return tuple(spots), columns, rows


def ground(row: int, x: float) -> float:
    """How high the terrace is at x. The same for ever, whatever is in view."""
    i, k = x * .0085, row * 1.7 + .6
    return row * DEEP - 9 * (math.sin(i + k) + .45 * math.sin(i * 2.2 + k * 2.3))


def _ridge(points, bottom: float, fill: str) -> str:
    return f'<path d="M{points[0][0]:.0f} {bottom:.0f}' + "".join(f"L{x:.0f} {y:.1f}" for x, y in points) + f'V{bottom:.0f}z" fill="{fill}"/>'


LEAF, LEAF_SHADE = ld("#3f6e4e", "#133a3b"), ld("#315a40", "#0b2a2c")
ROOF, ROOF_SHADE, SLIT = ld("#b04c32", "#c4654a"), ld("#8a3824", "#8c4234"), ld("#6d5a45", "#ffe2a0")
SUN, STARS, MOON = ld("#fff6dc", "transparent"), ld("transparent", "#e9fbf0"), ld("transparent", "#f3f7dc")
PATH = ld("#e9ddb4", "#5d8b80")


def _tree(x: float, y: float, k: float) -> str:
    return (f'<g transform="translate({x:.0f} {y:.0f}) scale({k:.2f})"><path d="M-2-6h4v9h-4z" fill="#2a2018"/><path d="M0-52c9 15 15 27 17 41 0 7-34 7-34 0 2-14 8-26 17-41z" fill="{LEAF}"/>'
            f'<path d="M0-52c9 15 15 27 17 41 0 4-9 5-17 5z" fill="{LEAF_SHADE}"/></g>')


def _tower(x: float, y: float, k: float) -> str:
    wood, stone, shade = ld("#6d5a45", "#1b3a3c"), ld("#e6dcc4", "#7ea099"), ld("#c3b797", "#4d716d")
    return (f'<g transform="translate({x:.0f} {y:.0f}) scale({k:.3f})"><g class="beam"><path d="M0-168L430-236v112z" fill="url(#ray)"/><path d="M0-168L-340-215v84z" fill="url(#ray2)"/></g>'
            f'<circle cy="-166" r="62" fill="url(#pool)"/><path d="M-90 26C-50-22 50-22 94 26z" fill="{ld(*LAND[0])}"/><path d="M-19 0l6-142h26l6 142z" fill="{stone}"/><path d="M4 0l1-142h8l6 142z" fill="{shade}"/>'
            f'<path d="M-20-142h40l-5-10h-30z" fill="{wood}"/><path d="M-12-178h24v26h-24z" fill="#ffeeb5"/><path d="M-12-178v26M0-178v26M12-178v26" stroke="{wood}" stroke-width="2.5"/>'
            f'<path d="M-18-178h36L0-204z" fill="{ROOF}"/><path d="M0-178h18L0-204z" fill="{ROOF_SHADE}"/>'
            f'<path d="M-5-60h10v15H-5zM-5-104h10v13H-5z" fill="{SLIT}"/><path d="M-6 0v-16a6 6 0 0 1 12 0V0z" fill="#5a3b28"/></g>')


def mark_of(status: str) -> str:
    """The same shapes as in the list, 20 by 20."""
    lines = 'fill="none" stroke="var(--sign)" stroke-width="2.2" stroke-linecap="round"'
    return {"ok": f'<circle cx="10" cy="10" r="9" fill="var(--ok)"/><path d="M6 10.5l2.7 2.7 5.5-5.8" {lines}/>',
            "degraded": f'<path d="M10 1L19.5 18.5h-19z" fill="var(--degraded)"/><path d="M10 7.5v5M10 15.3v.2" {lines}/>',
            "down": f'<rect x="1" y="1" width="18" height="18" rx="3" fill="var(--down)"/><path d="M6 6l8 8M14 6l-8 8" {lines}/>',
            "paused": f'<circle cx="10" cy="10" r="9" fill="var(--unknown)"/><path d="M7.7 6.5v7M12.3 6.5v7" {lines}/>'}.get(
        status, f'<circle cx="10" cy="10" r="9" fill="var(--unknown)"/><path d="M7.7 7.8a2.4 2.4 0 1 1 3.4 2.3c-.8.4-1.1.8-1.1 1.6M10 14.6v.2" {lines}/>')


def lines_of(name: str, room: int) -> list[str]:
    """A name on one or two lines, shortened if it still doesn't fit."""
    lines = [""]
    for word in name.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > room:
            lines.append(word)
        else:
            lines[-1] = f"{lines[-1]} {word}".strip()
    if len(lines) > 2:
        lines = [lines[0], " ".join(lines[1:])]
    return [x if len(x) <= room else x[:room - 1].rstrip() + "…" for x in lines]


def _land(shape: str, columns: int, rows: int) -> tuple[str, str, tuple[float, float, float, float]]:
    """Everything that isn't a project: sky, hills, tower, and the terraces with their trees."""
    s = SHAPES[shape]
    width, below = columns * WIDE + 36, (rows - 1) * DEEP + 62
    above = 60 + s.sky * width
    above = max(above, width / s.flat - below)
    if s.steep and width < (above + below) * s.steep:
        width = (above + below) * s.steep
        above = max(above, 60 + s.sky * width)
        width = max(width, (above + below) * s.steep)
    left, k = -width / 2, width / 800
    moon = left + width * (.92 if shape in ("wall", "tall") else .13)  # on the wall, the headline is on the left

    def far(level: float, high: float, a: float) -> list[tuple[float, float]]:
        return [(left - 5 + (width + 10) * i / 24, -level - high * (math.sin(i * .42 + a) + .45 * math.sin(i * .93 + a * 2.3))) for i in range(25)]
    stars = "".join(f'<circle cx="{left + rnd(i) * width:.0f}" cy="{-above + rnd(i + 99) * above * .72:.0f}" r="{(.7 + rnd(i + 7) * 1.2) * k:.2f}" opacity="{.35 + rnd(i + 3) * .6:.2f}"/>' for i in range(60))
    back = [f'<rect x="{left:.0f}" y="{-above:.0f}" width="{width:.0f}" height="{above + below:.0f}" fill="url(#sky)"/>',
            f'<circle cx="{moon:.0f}" cy="{-above * .72:.0f}" r="{26 * k:.1f}" fill="{SUN}"/><g fill="{STARS}">{stars}</g>',
            f'<path transform="translate({moon:.0f} {-above * .72:.0f}) scale({k:.2f})" d="M0-30a30 30 0 1 0 28 40A24 24 0 0 1 0-30z" fill="{MOON}"/>',
            _ridge(far(58 + 46 * k, 17 * k, 1.1), below, ld("#b9c9b4", "#3a6a69")), _ridge(far(36 + 22 * k, 13 * k, 3.4), below, ld("#9db69f", "#29575a")),
            _tower(width * .2, -40 - 30 * k, k * .92)]
    front = []
    for r in range(rows):
        points = [(x, ground(r, x) - 18) for x in (left - 5 + (width + 10) * i / 32 for i in range(33))]
        path = "".join(f"{'M' if not i else 'L'}{x:.0f} {y + 25:.1f}" for i, (x, y) in enumerate(points))
        front.append(_ridge(points, below, ld(*LAND[min(r, len(LAND) - 1)])) + f'<path d="{path}" fill="none" stroke="{PATH}" stroke-width="7" opacity=".28"/>')
    return "".join(back), front, (left, -above, width, above + below)


def _trees(row: int, left: float, right: float, taken: set[int]) -> str:
    """Trees between the buildings, and a few on every empty place. Each has its own fixed spot."""
    found = []
    for c in range(math.floor(left / WIDE) - 1, math.ceil(right / WIDE) + 1):
        seed = c * 7 + row * 31
        if rnd(seed) < .62:
            x = (c + .5) * WIDE + (rnd(seed + 1) - .5) * 10
            found.append((x, ground(row, x) - 7, .5 + rnd(seed + 2) * .35))
        if c not in taken:
            for i in range(1 + int(rnd(seed + 5) * 3)):
                x = c * WIDE + (rnd(seed + 6 + i) - .5) * 70
                found.append((x, ground(row, x) - 4 + rnd(seed + 9 + i) * 34, .5 + rnd(seed + 13 + i) * .5))
    return "".join(_tree(*t) for t in sorted(found, key=lambda t: t[1]))


@lru_cache(maxsize=16)
def draw(houses: tuple[House, ...], shape: str, links: bool = True) -> str:
    """The whole picture as SVG. Names and labels are escaped here."""
    s = SHAPES[shape]
    spots, columns, rows = cells(shape, max((h.place for h in houses), default=0))
    back, front, (left, top, width, tall) = _land(shape, columns, rows)
    unit = width / s.pixels
    size = min(max(s.text * unit, 11), 24)
    room, sign = max(8, int(WIDE / size / .54)), min(max(24 * unit, 15), 36)
    names, signs, rest = [], [], [[] for _ in range(rows)]
    here = [set() for _ in range(rows)]
    for h in sorted(houses, key=lambda h: h.place):
        c, r = spots[h.place]
        x, k = c * WIDE + (rnd(h.place + 5) - .5) * 14, 1 + min(r, 5) * .03
        y = ground(r, x)
        here[r].add(c)
        body = house(h.kind, h.hue, h.strength, h.status)
        if h.status != "ok":
            high = height(h.kind) * k
            over = high * .55 + sign / 2 if h.status == "unknown" else high + sign * .8  # in the middle of the fog, or above the roof
            signs.append(f'<g class="sign" transform="translate({x - sign / 2:.1f} {y - over:.1f}) scale({sign / 20:.2f})">{mark_of(h.status)}</g>')
        label = escape(h.label, quote=True)
        body = f'<title>{label}</title><path d="M-54 14V{-height(h.kind)}H54V14z" fill="transparent"/>{body}'
        place = f'data-n="{h.place}" transform="translate({x:.1f} {y:.1f}) scale({k:.2f})"'
        rest[r].append(f'<a class="b" href="{escape(h.url, quote=True)}" tabindex="-1" {place}>{body}</a>' if links else f"<g {place}>{body}</g>")
        words = "".join(f'<tspan x="{x:.0f}" dy="{size if i else 0:.1f}">{escape(line)}</tspan>' for i, line in enumerate(lines_of(h.name, room)))
        shown = rows <= 2 or not links or h.status not in ("ok", "paused")
        names.append(f'<text class="name{" show" if shown else ""}" data-n="{h.place}" x="{x:.0f}" y="{y + 8 + size:.1f}" font-size="{size:.1f}" stroke-width="{size * .28:.1f}">{words}</text>')
    middle = "".join(front[r] + _trees(r, left, left + width, here[r]) + "".join(rest[r]) for r in range(rows))
    return f'<svg class="v-{shape}" viewBox="{left:.0f} {top:.0f} {width:.0f} {tall:.0f}" preserveAspectRatio="xMidYMax slice" aria-hidden="true">{back}{middle}{"".join(names)}{"".join(signs)}</svg>'


# Shared by all pictures on a page.
DEFS = ('<svg class="defs" width="0" height="0" aria-hidden="true"><defs>'
        '<linearGradient id="sky" x2="0" y2="1"><stop stop-color="var(--sky)"/><stop offset=".55" stop-color="light-dark(#fbe9c6,#1d5058)"/><stop offset="1" stop-color="light-dark(#dfe8cf,#5d8b80)"/></linearGradient>'
        '<radialGradient id="pool"><stop stop-color="light-dark(transparent,#ffd891)" stop-opacity=".55"/><stop offset="1" stop-color="light-dark(transparent,#ffd891)" stop-opacity="0"/></radialGradient>'
        '<linearGradient id="ray"><stop stop-color="light-dark(transparent,#fff2c9)" stop-opacity=".7"/><stop offset="1" stop-color="light-dark(transparent,#fff2c9)" stop-opacity="0"/></linearGradient>'
        '<linearGradient id="ray2"><stop stop-color="light-dark(transparent,#fff2c9)" stop-opacity="0"/><stop offset="1" stop-color="light-dark(transparent,#fff2c9)" stop-opacity=".5"/></linearGradient></defs></svg>')
