"""The village: every app is a building on the terraces below a lantern tower. Pure drawing.

Every place has a fixed spot in the landscape. When more apps come, the view zooms out.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from itertools import count

# Width, wall height, roof height and depth.
KINDS = {"cottage": (56, 30, 26, 24), "tower": (32, 78, 28, 16), "barn": (70, 34, 34, 30), "mill": (36, 58, 20, 16), "inn": (66, 56, 26, 26),
         "forge": (58, 36, 20, 26), "library": (60, 46, 0, 24), "house": (46, 50, 24, 22), "hall": (78, 40, 16, 22)}
CHIMNEYS = ("forge", "inn", "cottage", "house")
LIT, DARK = "light-dark(#ffdf7e,#ffe2a0)", "light-dark(#5b4a42,#150b08)"


def ld(day: str, night: str) -> str:
    """A colour that follows the light or dark theme by itself."""
    return f"light-dark({day},{night})"


def looks(number: int) -> tuple[str, int]:
    """Kind and hue of the building. They follow from the number, so neighbours differ."""
    names = list(KINDS)
    return names[(number + number // len(names) * 2) % len(names)], (18 + number * 137) % 360


def poly(points, fill: str, more: str = "") -> str:
    return f'<path d="M{"L".join(f"{x:.4g} {y:.4g}" for x, y in points)}z" fill="{fill}"{more}/>'


def fog(width: float, height: float) -> str:
    puffs = ((-.3, -.2, .55), (.28, -.36, .6), (-.05, -.62, .5), (.05, -.08, .75))
    return '<g class="fog">' + "".join(
        f'<ellipse cx="{x * width:.0f}" cy="{y * height:.0f}" rx="{r * width:.0f}" ry="{height * .2:.0f}" fill="light-dark(#fffaf0,#b9a294)" opacity=".66"/>' for x, y, r in puffs) + "</g>"


def smoke(size: float) -> str:
    """Three puffs on their way up. They also look like smoke when nothing moves."""
    return "".join(f'<circle class="puff p{i}" cx="{(0, 3, -1)[i]}" cy="{-size * 2.6 * i:.4g}" r="{size * (1.7 + i * .5):.3g}" fill="url(#puff)" opacity="{.9 - i * .25:.2f}"/>' for i in range(3))


@lru_cache(maxsize=512)
def house(kind: str, hue: int, status: str) -> str:
    """One building, standing on (0, 0). Lit is online, dark is not answering, fog is not known yet."""
    w, h, roof_h, d = KINDS[kind]
    x, e, on = -(w + d) / 2, 6, status == "up"
    s = 32

    def tint(day: int, night: int, more: int = 0) -> str:
        return ld(f"hsl({hue} {s + more}% {day}%)", f"hsl({hue} {max(0, s + more - 2)}% {night}%)")
    front, side, roof, ridge = tint(80, 34), tint(64, 22), tint(42, 16, 8), tint(53, 25, 8)
    o = [f'<ellipse cy="4" rx="{w}" ry="13" fill="url(#pool)"/>' if on else "", f'<ellipse cx="{d * .4:.4g}" cy="2" rx="{(w + d) * .62:.4g}" ry="6" fill="#000" opacity=".22"/>',
         poly([(x + w, 0), (x + w + d, -e), (x + w + d, -h - e), (x + w, -h)], side)]
    if kind == "library":
        o.append(f'<path d="M{x} 0V{-h}h{w}V0z" fill="{front}"/><path d="M{x - 4} {-h}h{w + 8}l{d} {-e}v-7h-{w + d + 8}z" fill="{ridge}"/>'
                 f'<path d="M{x + 8} {-h - 7}a{(w + d - 16) / 2} 27 0 0 1 {w + d - 16} -5z" fill="{roof}"/>'
                 f'<path d="M{x + 8} {-h - 7}a{(w + d - 16) / 2} 27 0 0 1 {(w + d) / 2 - 8} -26c-14 6-20 14-20 26z" fill="{ridge}"/>')
    else:
        m = x + w / 2
        o += [poly([(x, 0), (x + w, 0), (x + w, -h), (m, -h - roof_h), (x, -h)], front),
              poly([(m, -h - roof_h), (m + d, -h - roof_h - e), (x + w + d + 5, -h - e + 4), (x + w + 5, -h + 5)], roof),
              poly([(m, -h - roof_h - 4), (x + w + 5, -h + 5), (x + w + 5, -h), (m, -h - roof_h - 9), (x - 5, -h), (x - 5, -h + 5)], ridge)]
    if kind in CHIMNEYS:
        c = x + w * .72 + d * .5
        o.append(f'<path d="M{c} {-h - roof_h - 17}h11v30h-11z" fill="{side}"/><path d="M{c - 2} {-h - roof_h - 20}h15v5h-15z" fill="{roof}"/>')
        if on:
            o.append(f'<g transform="translate({c + 5.5} {-h - roof_h - 25})">' + smoke(3.4) + "</g>")
    if kind == "mill":
        sail = "".join(f'<path transform="rotate({a})" d="M-2 0h4v-44h-4zM2-10h11v-33H2z" fill="light-dark(#fffaf0,#c9d6cf)" opacity=".92"/>' for a in (45, 135, 225, 315))
        o.append(f'<g transform="translate({x + w / 2} {-h - 3})"><g{" class=" + chr(34) + "sails" + chr(34) if on else ""}>{sail}</g><circle r="5" fill="{roof}"/></g>')
    if kind == "tower":
        o.append(f'<path d="M{x + w / 2} {-h - roof_h - 8}v-9" stroke="{roof}" stroke-width="2"/><g transform="translate({x + w / 2} {-h - roof_h - 17})"><path{" class=" + chr(34) + "flag" + chr(34) if on else ""} d="M0 0l12 4l-12 4z" fill="{ridge}" stroke="{roof}" stroke-linejoin="round"/></g>')
    rows, columns = max(1, (h - 18) // 18), max(2, w // 20)
    panes = [(x + (c + .5) * w / columns - 4, -h + 6 + r * 18) for r in range(rows) for c in range(columns)]
    panes = [p for p in panes if abs(p[0] + 4 - x - w / 2) > 10 or p[1] < -30]  # not through the door
    if roof_h > 22:
        panes.append((x + w / 2 - 4, -h - 8))

    def pane(at, fill: str, number: int) -> str:
        lamp = "" if not on else ' class="lamp out"' if number == hue % len(panes) else f' class="lamp l{(number + hue) % 4}"'
        return f'<rect{lamp} x="{at[0]:.4g}" y="{at[1]:.4g}" width="8" height="11" rx="1.5" fill="{fill}"/>'
    door = ld("#8d6a3a", "#c98d4a") if on else DARK
    o.append(f'<path d="M{x + w / 2 - 6} 0v-13a6 6 0 0 1 12 0v13z" fill="{door}"/>')
    o += [pane(p, LIT if on else DARK, i) for i, p in enumerate(panes)]
    o.append(poly([(x + w + d * .35, -h * .55 - 2), (x + w + d * .7, -h * .55 - 4), (x + w + d * .7, -h * .55 + 9), (x + w + d * .35, -h * .55 + 11)],
                  LIT if on else DARK))
    if not status:
        o.append(fog(w + d + 18, h + roof_h + 16))
    return "".join(o)


def height(kind: str) -> int:
    _, h, roof, _ = KINDS[kind]
    return h + roof + {"library": 32, "forge": 20, "inn": 20, "cottage": 20, "house": 20, "mill": 22, "tower": 16}.get(kind, 8)


WIDE, DEEP = 112, 142  # between two buildings, and between two terraces


@dataclass(frozen=True)
class House:
    place: int
    name: str
    url: str
    label: str      # what a pointer shows: name and status
    status: str
    look: int       # decides the building and its colour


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
    "phone": Shape(((3, 1), (3, 2), (5, 2), (5, 3), (5, 4), (5, 5), (5, 6)), (0, 1), .32, 1.2, 0, 370, 12),
    "desk": Shape(((5, 1), (7, 1), (7, 2), (9, 2), (9, 3), (11, 3), (13, 3)), (2, 1), .3, 2.1, 1.45, 1150, 15),
}
LAND = (("#93a06b", "#423527"), ("#84945f", "#392f22"), ("#768855", "#30281d"), ("#697c4c", "#2a1f19"), ("#5d7045", "#241a15"), ("#52653e", "#1f1612"))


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


CLEARING = 104  # room for the campfire in front of the last terrace


def fire_size(columns: int) -> float:
    return min(1.7, max(.85, columns * WIDE / 760))


def ground(row: int, x: float) -> float:
    """How high the terrace is at x. The same for ever, whatever is in view."""
    i, k = x * .0085, row * 1.7 + .6
    return row * DEEP - 9 * (math.sin(i + k) + .45 * math.sin(i * 2.2 + k * 2.3))


def _ridge(points, bottom: float, fill: str) -> str:
    return f'<path d="M{points[0][0]:.0f} {bottom:.0f}' + "".join(f"L{x:.0f} {y:.1f}" for x, y in points) + f'V{bottom:.0f}z" fill="{fill}"/>'


LEAF, LEAF_SHADE = ld("#5c7443", "#2f3324"), ld("#4a6137", "#22261b")
ROOF, ROOF_SHADE, SLIT = ld("#b04c32", "#c4654a"), ld("#8a3824", "#8c4234"), ld("#6d5a45", "#ffe2a0")
SUN, STARS, MOON = ld("#fff6dc", "transparent"), ld("transparent", "#fff0d8"), ld("transparent", "#ffeccb")
PATH = ld("#f0dcae", "#a67a52")
CLOUD, FLY, SNOW = ld("#fffaf0", "transparent"), ld("transparent", "#ffe08a"), ld("#ffffff", "#fff3e2")


def _tree(x: float, y: float, k: float) -> str:
    return (f'<g transform="translate({x:.0f} {y:.0f}) scale({k:.2f})"><path d="M-2-6h4v9h-4z" fill="#2a2018"/><path d="M0-52c9 15 15 27 17 41 0 7-34 7-34 0 2-14 8-26 17-41z" fill="{LEAF}"/>'
            f'<path d="M0-52c9 15 15 27 17 41 0 4-9 5-17 5z" fill="{LEAF_SHADE}"/></g>')


def _tower(x: float, y: float, k: float) -> str:
    wood, stone, shade = ld("#6d5a45", "#3a241b"), ld("#ecdcc0", "#b0917a"), ld("#cdb795", "#77594a")
    return (f'<g transform="translate({x:.0f} {y:.0f}) scale({k:.3f})"><g class="beam"><path d="M0-168L430-236v112z" fill="url(#ray)"/><path d="M0-168L-340-215v84z" fill="url(#ray2)"/></g>'
            f'<circle cy="-166" r="62" fill="url(#pool)"/><path d="M-90 26C-50-22 50-22 94 26z" fill="{ld(*LAND[0])}"/><path d="M-19 0l6-142h26l6 142z" fill="{stone}"/><path d="M4 0l1-142h8l6 142z" fill="{shade}"/>'
            f'<path d="M-20-142h40l-5-10h-30z" fill="{wood}"/><path d="M-12-178h24v26h-24z" fill="#ffeeb5"/><path d="M-12-178v26M0-178v26M12-178v26" stroke="{wood}" stroke-width="2.5"/>'
            f'<path d="M-18-178h36L0-204z" fill="{ROOF}"/><path d="M0-178h18L0-204z" fill="{ROOF_SHADE}"/>'
            f'<path d="M-5-60h10v15H-5zM-5-104h10v13H-5z" fill="{SLIT}"/><path d="M-6 0v-16a6 6 0 0 1 12 0V0z" fill="#5a3b28"/></g>')


CROSS = ('<rect x="1" y="1" width="18" height="18" rx="3" fill="var(--off)"/>'
         '<path d="M6 6l8 8M14 6l-8 8" fill="none" stroke="var(--card)" stroke-width="2.2" stroke-linecap="round"/>')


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


def _campfire(x: float, y: float, k: float) -> str:
    """Logs, stones, two seats and a sleeping cat. The page puts a living fire on top; the drawn flame is for browsers that can't."""
    stones = "".join(poly([(a - 7, b + 4), (a - 5, b - 4), (a + 3, b - 5), (a + 8, b + 1), (a + 6, b + 5)], ld("#a39786", "#5d4a40")) for a, b in ((-30, 3), (-19, 9), (-4, 12), (12, 11), (26, 6), (34, 0)))
    bark, cut = ld("#7a5230", "#4e2f1c"), ld("#d9b07a", "#a87546")

    def seat(a: float, b: float, w: float) -> str:
        return (f'<ellipse cx="{a + w / 2}" cy="{b + 8}" rx="{w * .56}" ry="6" fill="#000" opacity=".2"/><path d="M{a} {b - 7}h{w}v14h-{w}z" fill="{bark}"/>'
                f'<ellipse cx="{a}" cy="{b}" rx="4" ry="7" fill="{bark}"/><ellipse cx="{a + w}" cy="{b}" rx="4" ry="7" fill="{cut}"/><ellipse cx="{a + w}" cy="{b}" rx="1.800" ry="3.200" fill="{bark}"/>')
    fur, stripe = ld("#d98a4a", "#c9773a"), ld("#a85f2a", "#8f4d22")
    cat = (f'<g transform="translate(78 8)"><ellipse cx="2" cy="6" rx="24" ry="5" fill="#000" opacity=".2"/><g class="cat"><path d="M-18 5c-3-14 8-20 20-19s20 9 17 19z" fill="{fur}"/>'
           f'<path d="M4-14l3 7M11-12l2 7M-3-13l1 6" stroke="{stripe}" stroke-width="2.500" stroke-linecap="round"/></g><path d="M-22-9l3 4 5-1 4-4 2 8c0 6-4 8-9 8s-8-3-7-8z" fill="{fur}"/>'
           f'<path d="M-18.500 0q1.500 1.500 3 0M-12.500 0q1.500 1.500 3 0" stroke="#3a1d10" fill="none" stroke-linecap="round"/><path d="M19 3c4 5-14 5-26 3" stroke="{stripe}" stroke-width="5" fill="none" stroke-linecap="round"/></g>')
    return (f'<g transform="translate({x:.0f} {y:.0f}) scale({k:.2f})"><ellipse cy="4" rx="190" ry="46" fill="url(#firelight)" class="glow"/><ellipse cy="6" rx="112" ry="21" fill="{PATH}" opacity=".35"/>'
            f'{seat(-112, 2, 52)}{cat}<path d="M-25 6L20-6l4 6L-21 12z" fill="{bark}"/><path d="M25 6L-20-6l-4 6L21 12z" fill="{ld("#69452a", "#402516")}"/><ellipse cx="-23" cy="9" rx="3" ry="4" fill="{cut}"/><ellipse cx="23" cy="9" rx="3" ry="4" fill="{cut}"/>'
            f'<g class="flame"><path d="M-17 2c-6-22 9-26 10-50 10 10 9 18 13 24 3-4 3-8 3-11 10 14 13 27 7 37z" fill="#f07a24"/><path d="M-9 2c-3-13 6-16 8-29 8 9 12 20 7 29z" fill="#ffd36b"/></g>{stones}'
            '<g transform="translate(0 -70)" class="firesmoke">' + smoke(8) + '</g>'
            + "".join(f'<circle class="ember e{i % 4} g{i % 3}" cx="{(rnd(i + 80) - .5) * 40:.0f}" cy="{-34 - rnd(i + 90) * 22:.0f}" r="{1.5 + rnd(i + 70) * 1.1:.1f}" fill="#ffb347"/>' for i in range(12)) + "</g>")


def _life(left: float, top: float, width: float, tall: float, k: float) -> str:
    """Clouds and birds by day, fireflies and a shooting star by night, and snow that only shows in December."""
    clouds = "".join(f'<g transform="translate({left + width * a:.0f} {top + tall * b:.0f}) scale({k * c:.2f})"><g class="cloud"><path d="M-60 0a16 16 0 0 1 14-22 26 26 0 0 1 48-8 20 20 0 0 1 34 8 14 14 0 0 1 8 22z" fill="{CLOUD}" opacity=".75"/></g></g>'
                     for a, b, c in ((.36, .13, 1), (.9, .09, .7)))
    birds = f'<g transform="translate({left + width * .5:.0f} {top + tall * .16:.0f}) scale({k:.2f})"><path class="birds" d="M0 0q6-7 12 0 6-7 12 0M34 12q5-6 10 0 5-6 10 0M22-14q4-5 8 0 4-5 8 0" fill="none" stroke="{ld("#6d4a3a", "transparent")}" stroke-width="2" stroke-linecap="round"/></g>'
    flies = "".join(f'<g transform="translate({left + width * (.05 + .9 * rnd(i + 40)):.0f} {top + tall * (.62 + .34 * rnd(i + 60)):.0f})"><circle class="fly f{i % 5}" r="{2.2 * max(k, .8):.1f}" fill="{FLY}"/></g>' for i in range(14))
    star = f'<g transform="translate({left + width * .3:.0f} {top + tall * .06:.0f}) scale({k:.2f})"><path class="shooting" d="M0 0l-70-26 68 30z" fill="{ld("transparent", "#fff0d8")}"/></g>'
    snow = f'<g class="snow"><rect x="{left:.0f}" y="{top - 460:.0f}" width="{width:.0f}" height="{tall + 460:.0f}" fill="url(#flakes)"/></g>'
    return f'<g class="life">{clouds}{birds}{star}{flies}{snow}</g>'


def _land(shape: str, columns: int, rows: int) -> tuple[str, str, tuple[float, float, float, float]]:
    """Everything that isn't an app: sky, hills, tower, and the terraces with their trees."""
    s = SHAPES[shape]
    width, below = columns * WIDE + 36, (rows - 1) * DEEP + 62 + CLEARING * fire_size(columns)
    above = 60 + s.sky * width
    above = max(above, width / s.flat - below)
    if s.steep and width < (above + below) * s.steep:
        width = (above + below) * s.steep
        above = max(above, 60 + s.sky * width)
        width = max(width, (above + below) * s.steep)
    left, k = -width / 2, width / 800
    moon = left + width * .13

    def far(level: float, high: float, a: float) -> list[tuple[float, float]]:
        return [(left - 5 + (width + 10) * i / 24, -level - high * (math.sin(i * .42 + a) + .45 * math.sin(i * .93 + a * 2.3))) for i in range(25)]
    stars = "".join(f'<circle cx="{left + rnd(i) * width:.0f}" cy="{-above + rnd(i + 99) * above * .72:.0f}" r="{(.7 + rnd(i + 7) * 1.2) * k:.2f}" opacity="{.35 + rnd(i + 3) * .6:.2f}"/>' for i in range(60))
    back = [f'<rect x="{left:.0f}" y="{-above:.0f}" width="{width:.0f}" height="{above + below:.0f}" fill="url(#sky)"/>',
            f'<circle cx="{moon:.0f}" cy="{-above * .72:.0f}" r="{26 * k:.1f}" fill="{SUN}"/><g fill="{STARS}">{stars}</g>',
            f'<path transform="translate({moon:.0f} {-above * .72:.0f}) scale({k:.2f})" d="M0-30a30 30 0 1 0 28 40A24 24 0 0 1 0-30z" fill="{MOON}"/>',
            _ridge(far(58 + 46 * k, 17 * k, 1.1), below, ld("#c9c49d", "#5c3b3c")), _ridge(far(36 + 22 * k, 13 * k, 3.4), below, ld("#aeb383", "#4d3331")),
            _tower(width * .2, -40 - 30 * k, k * .92)]
    front = []
    for r in range(rows):
        points = [(x, ground(r, x) - 18) for x in (left - 5 + (width + 10) * i / 32 for i in range(33))]
        path = "".join(f"{'M' if not i else 'L'}{x:.0f} {y + 25:.1f}" for i, (x, y) in enumerate(points))
        front.append(_ridge(points, below, ld(*LAND[min(r, len(LAND) - 1)])) + f'<path d="{path}" fill="none" stroke="{PATH}" stroke-width="7" opacity=".28"/>')
    ahead = [(x, (rows - 1) * DEEP + 58 + 5 * math.sin(x * .012 + 1)) for x in (left - 5 + (width + 10) * i / 32 for i in range(33))]
    front.append(_ridge(ahead, below, ld(*LAND[min(rows, len(LAND) - 1)])))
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
def draw(houses: tuple[House, ...], shape: str) -> str:
    """The whole picture as SVG. Names and labels are escaped here."""
    s = SHAPES[shape]
    spots, columns, rows = cells(shape, max((h.place for h in houses), default=0))
    back, front, (left, top, width, tall) = _land(shape, columns, rows)
    unit = width / s.pixels
    size = min(max(s.text * unit, 11), 24)
    room, sign = max(8, int(WIDE / size / .56)), min(max(24 * unit, 15), 36)
    names, signs, rest = [], [], [[] for _ in range(rows)]
    here = [set() for _ in range(rows)]
    for h in sorted(houses, key=lambda h: h.place):
        c, r = spots[h.place]
        x, k = c * WIDE + (rnd(h.place + 5) - .5) * 14, 1 + min(r, 5) * .03
        y = ground(r, x)
        here[r].add(c)
        kind, hue = looks(h.look)
        body = house(kind, hue, h.status)
        if h.status == "off":
            over = height(kind) * k + sign * .8
            signs.append(f'<g class="sign" transform="translate({x - sign / 2:.1f} {y - over:.1f}) scale({sign / 20:.2f})">{CROSS}</g>')
        label = escape(h.label, quote=True)
        body = f'<title>{label}</title><path d="M-54 14V{-height(kind)}H54V14z" fill="transparent"/><g class="body d{h.place % 8}">{body}</g>'
        place = f'transform="translate({x:.1f} {y:.1f}) scale({k:.2f})"'
        rest[r].append(f'<a class="b" href="{escape(h.url, quote=True)}" rel="noreferrer" tabindex="-1" {place}>{body}</a>')
        words = "".join(f'<tspan x="{x:.0f}" dy="{size if i else 0:.1f}">{escape(line)}</tspan>' for i, line in enumerate(lines_of(h.name, room)))
        names.append(f'<text class="sign-name" x="{x:.0f}" y="{y + 8 + size:.1f}" font-size="{size:.1f}" stroke-width="{size * .28:.1f}">{words}</text>')
    middle = "".join(front[r] + _trees(r, left, left + width, here[r]) + "".join(rest[r]) for r in range(rows))
    f, fire_y = fire_size(columns), (rows - 1) * DEEP + 62 + CLEARING * fire_size(columns) * .68
    awake = sum(h.status == "up" for h in houses) / len(houses) if houses else .4
    # Where the living fire goes, in parts of the picture, and how strongly it burns: the more apps are awake, the bigger.
    spot = " ".join(f"{n:.2f}" for n in (100 * (-62 * f - left) / width, 100 * (fire_y - 104 * f - top) / tall, 100 * 124 * f / width, 100 * 112 * f / tall, .3 + .5 * awake))
    middle += front[rows] + _campfire(0, fire_y, f)
    life = _life(left, top, width, tall, width / 800)
    many = " many" if len(houses) > 12 else ""  # then less moves at once, so phones keep up
    return f'<svg class="v-{shape}{many}" data-fire="{spot}" viewBox="{left:.0f} {top:.0f} {width:.0f} {tall:.0f}" preserveAspectRatio="xMidYMax slice" aria-hidden="true">{back}{middle}{life}{"".join(signs)}{"".join(names)}</svg>'


# Shared by all pictures on a page.
DEFS = ('<svg class="defs" width="0" height="0" aria-hidden="true"><defs>'
        '<linearGradient id="sky" x2="0" y2="1"><stop stop-color="var(--sky)"/><stop offset=".55" stop-color="light-dark(#fdeac8,#5a2c39)"/><stop offset="1" stop-color="light-dark(#f3e5c0,#b4603a)"/></linearGradient>'
        '<radialGradient id="firelight"><stop stop-color="#ff9a3c" stop-opacity=".6"/><stop offset="1" stop-color="#ff9a3c" stop-opacity="0"/></radialGradient>'
        '<pattern id="flakes" width="460" height="460" patternUnits="userSpaceOnUse">' + "".join(f'<circle cx="{rnd(i + 200) * 450 + 4:.0f}" cy="{rnd(i + 300) * 450 + 4:.0f}" r="{1 + rnd(i + 400) * 1.7:.1f}" fill="{SNOW}" opacity=".8"/>' for i in range(58)) + '</pattern>'
        '<radialGradient id="puff"><stop stop-color="light-dark(#fff,#d9c0ae)" stop-opacity=".75"/><stop offset=".45" stop-color="light-dark(#fff,#d9c0ae)" stop-opacity=".45"/><stop offset="1" stop-color="light-dark(#fff,#d9c0ae)" stop-opacity="0"/></radialGradient>'
        '<radialGradient id="pool"><stop stop-color="light-dark(transparent,#ffd891)" stop-opacity=".55"/><stop offset="1" stop-color="light-dark(transparent,#ffd891)" stop-opacity="0"/></radialGradient>'
        '<linearGradient id="ray"><stop stop-color="light-dark(transparent,#fff2c9)" stop-opacity=".7"/><stop offset="1" stop-color="light-dark(transparent,#fff2c9)" stop-opacity="0"/></linearGradient>'
        '<linearGradient id="ray2"><stop stop-color="light-dark(transparent,#fff2c9)" stop-opacity="0"/><stop offset="1" stop-color="light-dark(transparent,#fff2c9)" stop-opacity=".5"/></linearGradient></defs></svg>')
