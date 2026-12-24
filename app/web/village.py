"""The drawing on the home page and the wall, made from what the list shows."""
from __future__ import annotations

import hashlib
from functools import lru_cache

from markupsafe import Markup

from app import scene
from app.config import VERSION
from app.web import text
from app.web.view import ProjectView

SHAPES = {"home": ("desk", "phone"), "wall": ("wall", "tall")}


def houses(found: list[ProjectView]) -> tuple[scene.House, ...]:
    return tuple(sorted((scene.House(p.row["place"] or 0, p.row["name"], f"/projects/{p.row['slug']}", f"{p.row['name']}: {text.t('status.' + p.status)}", p.status,
                                     *scene.looks(p.row["place"] or 0, *p.look)) for p in found), key=lambda h: h.place))


@lru_cache(maxsize=16)
def mark(all_: tuple[scene.House, ...]) -> str:
    """Changes when the drawing does, so it's only sent again when needed."""
    return hashlib.sha256(f"{VERSION}{all_}".encode()).hexdigest()[:16]


def picture(all_: tuple[scene.House, ...], where: str) -> Markup:
    return Markup(scene.DEFS + "".join(scene.draw(all_, shape, links=where == "home") for shape in SHAPES[where]))


def small(p: ProjectView) -> Markup:
    """One building on its own, for the page of a project."""
    kind, hue, strength = scene.looks(p.row["place"] or 0, *p.look)
    return Markup(scene.DEFS + f'<svg class="own" viewBox="-60 -124 120 136" aria-hidden="true">{scene.house(kind, hue, strength, p.status)}</svg>')


def choices(p: ProjectView) -> dict[str, Markup]:
    """A picture of every building. The one without a name is what this project gets by itself."""
    said = next(((c.report["building"], c.report["colour"]) for c in p.checks if c.report), ("", ""))
    return {"": Markup(scene.preview(*scene.looks(p.row["place"] or 0, *said))), **{k: Markup(scene.preview(k)) for k in scene.KINDS}}
