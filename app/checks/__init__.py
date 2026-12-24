"""Finds every check type in this folder. Nothing else keeps a list."""
from __future__ import annotations

import pkgutil
from functools import lru_cache
from importlib import import_module

from app.checks.base import CheckType


@lru_cache
def types() -> dict[str, CheckType]:
    found = {}
    for item in pkgutil.iter_modules(__path__):
        if item.name not in ("base", "net"):
            check = import_module(f"{__name__}.{item.name}").CHECK
            found[check.name] = check
    return dict(sorted(found.items(), reverse=True))
