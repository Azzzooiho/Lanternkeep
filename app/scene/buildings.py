"""The buildings. Adding one means adding a line to KINDS, a branch in `house` if it needs a special part, and its name in the locale files."""
from __future__ import annotations

import colorsys
from functools import lru_cache

# Width, wall height, roof height and depth.
KINDS = {"cottage": (56, 30, 26, 24), "tower": (32, 78, 28, 16), "barn": (70, 34, 34, 30), "mill": (36, 58, 20, 16), "inn": (66, 56, 26, 26),
         "forge": (58, 36, 20, 26), "library": (60, 46, 0, 24), "house": (46, 50, 24, 22), "hall": (78, 40, 16, 22)}
LIT, DARK, WARM = "light-dark(#ffdf7e,#ffe2a0)", "light-dark(#49565a,#0a191c)", "light-dark(#ff9d2e,#ffb35c)"


def ld(day: str, night: str) -> str:
    """A colour that follows the light or dark theme by itself."""
    return f"light-dark({day},{night})"


def looks(place: int, building: str, colour: str) -> tuple[str, int, int]:
    """Kind, hue and strength of colour. Whatever isn't chosen, or isn't known, follows from the place, so neighbours differ."""
    names = list(KINDS)
    kind = building if building in KINDS else names[(place + place // len(names) * 2) % len(names)]
    if len(colour) == 7:
        try:
            h, _, s = colorsys.rgb_to_hls(*(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            return kind, round(h * 360), round(min(s, .5) * 100)
        except ValueError:
            pass
    return kind, (18 + place * 137) % 360, 32


def poly(points, fill: str, more: str = "") -> str:
    return f'<path d="M{"L".join(f"{x:.4g} {y:.4g}" for x, y in points)}z" fill="{fill}"{more}/>'


def fog(width: float, height: float) -> str:
    puffs = ((-.3, -.2, .55), (.28, -.36, .6), (-.05, -.62, .5), (.05, -.08, .75))
    return '<g class="fog">' + "".join(
        f'<ellipse cx="{x * width:.0f}" cy="{y * height:.0f}" rx="{r * width:.0f}" ry="{height * .2:.0f}" fill="light-dark(#f7faf3,#9db4b3)" opacity=".66"/>' for x, y, r in puffs) + "</g>"


@lru_cache(maxsize=512)
def house(kind: str, hue: int, strength: int, status: str) -> str:
    """One building, standing on (0, 0). Lit is fine, half lit and flickering is trouble, dark is down, fog is unknown, shutters are paused."""
    w, h, roof_h, d = KINDS[kind]
    x, e, on = -(w + d) / 2, 6, status in ("ok", "degraded")
    s = strength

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
    if kind in ("forge", "inn"):
        c = x + w * .72 + d * .5
        o.append(f'<path d="M{c} {-h - roof_h - 17}h11v30h-11z" fill="{side}"/><path d="M{c - 2} {-h - roof_h - 20}h15v5h-15z" fill="{roof}"/>')
        if on:
            o.append(f'<path d="M{c + 5} {-h - roof_h - 22}c-7-9 8-13 1-23s9-13 3-22" stroke="light-dark(#fff,#9fb8b4)" stroke-width="5" opacity=".4" fill="none" stroke-linecap="round"/>')
    if kind == "mill":
        sail = "".join(f'<path transform="rotate({a})" d="M-2 0h4v-44h-4zM2-10h11v-33H2z" fill="light-dark(#fffaf0,#c9d6cf)" opacity=".92"/>' for a in (45, 135, 225, 315))
        o.append(f'<g transform="translate({x + w / 2} {-h - 3})"><g{" class=" + chr(34) + "sails" + chr(34) if status == "ok" else ""}>{sail}</g><circle r="5" fill="{roof}"/></g>')
    if kind == "tower":
        o.append(f'<path d="M{x + w / 2} {-h - roof_h - 8}v-9l11 4l-11 4" stroke="{roof}" stroke-width="2" fill="{ridge}"/>')
    rows, columns = max(1, (h - 18) // 18), max(2, w // 20)
    panes = [(x + (c + .5) * w / columns - 4, -h + 6 + r * 18) for r in range(rows) for c in range(columns)]
    panes = [p for p in panes if abs(p[0] + 4 - x - w / 2) > 10 or p[1] < -30]  # not through the door
    if roof_h > 22:
        panes.append((x + w / 2 - 4, -h - 8))

    def pane(at, fill: str) -> str:
        return f'<rect x="{at[0]:.4g}" y="{at[1]:.4g}" width="8" height="11" rx="1.5" fill="{fill}"/>'
    door = ld("#8d6a3a", "#c98d4a") if on else DARK
    o.append(f'<path d="M{x + w / 2 - 6} 0v-13a6 6 0 0 1 12 0v13z" fill="{door}"/>')
    if status == "degraded":
        o += [pane(p, DARK) for p in panes[1::2]] + ['<g class="flick">', *(pane(p, WARM) for p in panes[::2]), "</g>"]
    elif status == "paused":  # closed shutters
        o += [pane(p, ridge) + f'<path d="M{p[0] + 1:.4g} {p[1] + 3.5:.4g}h6m-6 4h6" stroke="{roof}" stroke-width="1.4"/>' for p in panes]
    else:
        o += [pane(p, LIT if on else DARK) for p in panes]
    o.append(poly([(x + w + d * .35, -h * .55 - 2), (x + w + d * .7, -h * .55 - 4), (x + w + d * .7, -h * .55 + 9), (x + w + d * .35, -h * .55 + 11)],
                  LIT if status == "ok" else ridge if status == "paused" else DARK))
    if status == "unknown":
        o.append(fog(w + d + 18, h + roof_h + 16))
    return "".join(o)


def height(kind: str) -> int:
    _, h, roof, _ = KINDS[kind]
    return h + roof + {"library": 32, "forge": 20, "inn": 20, "mill": 22, "tower": 16}.get(kind, 8)


def preview(kind: str, hue: int = 34, strength: int = 32) -> str:
    """A small picture of a building, for the form where one can be chosen."""
    return f'<svg viewBox="-60 -128 120 140" width="72" height="84" aria-hidden="true">{house(kind, hue, strength, "ok")}</svg>'
