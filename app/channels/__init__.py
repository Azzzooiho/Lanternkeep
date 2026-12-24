"""Finds every way of sending alerts in this folder. Nothing else keeps a list."""
from __future__ import annotations

import pkgutil
from functools import lru_cache
from importlib import import_module

from app.channels.base import Channel


@lru_cache
def channels() -> dict[str, Channel]:
    found = (import_module(f"{__name__}.{item.name}").CHANNEL for item in pkgutil.iter_modules(__path__) if item.name != "base")
    return {c.name: c for c in sorted(found, key=lambda c: c.name)}
