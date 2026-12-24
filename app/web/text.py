"""All wording comes from locales/*.json. Templates and routes only use keys."""
from __future__ import annotations

import json
import time
from functools import lru_cache
from importlib import resources

from app.checks.base import seconds
from app.config import PRODUCT_NAME


@lru_cache
def _words(language: str) -> dict[str, str]:
    return json.loads(resources.files("app").joinpath("locales", f"{language}.json").read_text(encoding="utf-8"))


def has(key: str) -> bool:
    return key in _words("en")


def t(key: str, **args) -> str:
    words = _words("en")
    if args.get("n") == 1 and f"{key}.one" in words:
        key = f"{key}.one"
    return words.get(key, key).format_map({"app": PRODUCT_NAME, "command": PRODUCT_NAME.lower(), **args})


def outline(notes: str) -> list[tuple[str, str]]:
    """Release notes as plain lines: headings, points and paragraphs. Whatever else is in there stays ordinary text."""
    found: list[tuple[str, str]] = []
    for line in notes.replace("**", "").replace("`", "").splitlines():
        kind = "head" if line.startswith("#") else "point" if line.startswith(("- ", "* ")) else "text"
        words = line.lstrip("#-* ").strip()
        if not words:
            found.append(("gap", ""))
        elif kind == "text" and found and found[-1][0] in ("point", "text"):  # a wrapped line
            found[-1] = (found[-1][0], f"{found[-1][1]} {words}")
        else:
            found.append((kind, words))
    return [f for f in found if f[0] != "gap"]


def spell(length: int) -> str:
    """A length of time in words, rounded down to its biggest unit."""
    for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if length >= size:
            return t(f"span.{unit}", n=length // size)
    return t("span.seconds", n=max(0, length))


def ago(moment: int | None, now: float | None = None) -> str:
    if not moment:
        return t("time.never")
    length = int((now if now is not None else time.time()) - moment)
    return t("time.now") if length < 60 else t("time.ago", span=spell(length))


def exact(moment: int | None) -> str:
    if not moment:
        return t("time.never")
    when = time.localtime(moment)
    return t("time.exact", month=t(f"month.{when.tm_mon}"), day=when.tm_mday, year=when.tm_year,
             at=f"{when.tm_hour:02}:{when.tm_min:02}")


def say(key: str, args: dict | None = None) -> str:
    """A message kept in the database, in words. A moment is told as how long ago it was."""
    args = dict(args or {})
    if "at" in args:
        args["when"] = ago(args["at"])
    if "problem" in args:
        args["problem"] = t(args["problem"], **args.pop("args", {}))
    return t(key, **args)


def amount(value: float) -> str:
    """A number that is easy to read: 1,234 or 0.52."""
    if abs(value) >= 1e15:
        return f"{value:.3g}"
    return f"{value:,.0f}" if value == int(value) else f"{value:,.1f}" if abs(value) >= 100 else f"{value:,.2f}".rstrip("0").rstrip(".")


def every(value) -> str:
    return spell(value if isinstance(value, int) else seconds(value))


def problem_with(problem: dict) -> str:
    """What is wrong with a project file, with the line to look at."""
    args = dict(problem["args"])
    if "problem" in args:
        args["problem"] = t(args["problem"], **args.pop("args", {}))
    words = t(problem["key"], **args)
    return t("file.at_line", line=problem["line"], problem=words) if problem.get("line") else words
