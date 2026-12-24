"""What every check type has in common. A new type is one file in this folder, plus its words in locales/."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlsplit

from app.contract import Report

STATUSES = ("ok", "degraded", "down", "unknown")
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


class BadSetting(ValueError):
    """`key` is a locale key, `name` the setting it is about."""

    def __init__(self, name: str, key: str, /, **args):
        super().__init__(f"{name}: {key}")
        self.name, self.key, self.args_ = name, key, args


def seconds(value: Any) -> int:
    """"90s", "5m", "24h" or "7d" in seconds."""
    match = re.fullmatch(r"\s*(\d{1,6})\s*([smhd])\s*", str(value))
    if not match:
        raise ValueError
    return int(match[1]) * UNITS[match[2]]


def duration(value: int) -> str:
    """The shortest exact way to write a number of seconds."""
    for unit, size in reversed(UNITS.items()):
        if value and value % size == 0:
            return f"{value // size}{unit}"
    return f"{value}s"


@dataclass(frozen=True)
class Setting:
    name: str
    kind: str = "text"       # text, url, number, duration, yes
    default: Any = ""
    required: bool = False
    low: int = 0
    high: int = 1_000_000
    advanced: bool = False

    def clean(self, value: Any) -> Any:
        """The value in the form the check uses, or BadSetting."""
        if value is None or value == "":
            if self.required:
                raise BadSetting(self.name, "setting.required")
            return self.default
        if self.kind == "yes":
            if isinstance(value, bool):
                return value
            raise BadSetting(self.name, "setting.yes")
        if self.kind == "number":
            try:
                if isinstance(value, bool) or int(value) != float(value):
                    raise ValueError
                number = int(value)
            except (TypeError, ValueError, OverflowError):
                raise BadSetting(self.name, "setting.number") from None
            if not self.low <= number <= self.high:
                raise BadSetting(self.name, "setting.range", low=self.low, high=self.high)
            return number
        if not isinstance(value, str) or len(value) > 500 or any(ord(c) < 32 for c in value):
            raise BadSetting(self.name, "setting.text")
        value = value.strip()
        if self.kind == "duration":
            try:
                length = seconds(value)
            except ValueError:
                raise BadSetting(self.name, "setting.duration") from None
            if not self.low <= length <= self.high:
                raise BadSetting(self.name, "setting.range", low=duration(self.low), high=duration(self.high))
            return duration(length)
        if self.kind == "url":
            address(value, self.name)
        return value


def address(url: str, name: str = "url") -> tuple[str, int]:
    """The host and port behind an http(s) address."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise BadSetting(name, "setting.url") from None
    if parts.scheme not in ("http", "https") or not host or re.search(r"[\s\\]", url):
        raise BadSetting(name, "setting.url")
    if parts.username is not None:
        raise BadSetting(name, "setting.url_secret")
    return host.lower(), port or (443 if parts.scheme == "https" else 80)


@dataclass(frozen=True)
class Result:
    status: str
    message: str                                # locale key
    args: dict = field(default_factory=dict)
    detail: str = ""                            # technical, one click away
    measurements: dict[str, tuple[float, str]] = field(default_factory=dict)  # key: (value, unit)
    good_at: int | None = None                  # when it was last known good, if that isn't "now"
    report: Report | None = None                # what the project says about itself, if this check asks for that
    facts: dict = field(default_factory=dict)   # for the power log: when a machine started, or whether a UPS runs on its battery


@dataclass(frozen=True)
class Context:
    """What a check may need besides its settings."""
    now: int
    beat: dict | None = None                    # a heartbeat's last call: at, status, since (link created)
    gaps: list[tuple[int, int]] = ()            # when nobody was watching since that call: start and end
    token: str = ""                             # the project's password for its status page, if it has one
    token_lost: bool = False                    # there is one, but it can't be used here
    past: Callable[[str, int], list[tuple[int, float]]] = lambda key, length: []  # own measurements of the last so many seconds


class CheckType:
    name = ""
    settings: tuple[Setting, ...] = ()
    every = "1m"                                # how often, unless the owner chooses
    longest = 86400                             # seconds between two checks, at most
    fixed_every: int | None = None              # set when the owner has nothing to choose
    confirm = True                              # try twice before believing a change
    takes_token = False                         # whether the owner can give it a token
    reports = False                             # whether it normally comes back with a report
    guided = False                              # set up on a page of its own, so not offered in the plain list
    section = "app"                             # where it stands on the page to add something: app, machine or network
    limit = 20                                  # seconds after which it is cut off, whatever it is doing

    def clean(self, given: dict) -> dict:
        known = {s.name for s in self.settings}
        for name in given:
            if name not in known:
                raise BadSetting(name, "setting.unknown", name=name)
        return {s.name: s.clean(given.get(s.name)) for s in self.settings}

    def target(self, config: dict) -> tuple[str, int] | None:
        """The address it contacts, which the owner must have approved."""
        return None

    def targets(self, config: dict) -> list[tuple[str, int]]:
        """All addresses it contacts. Port 0 stands for a ping."""
        one = self.target(config)
        return [one] if one else []

    async def run(self, config: dict, context: Context) -> Result:
        raise NotImplementedError


def shown_target(targets: list[tuple[str, int]]) -> str:
    """Addresses as the owner sees and approves them."""
    return ", ".join(f"{host}:{port}" if port else host for host, port in targets)


HOST = r"[A-Za-z0-9_]([A-Za-z0-9_.-]{0,251}[A-Za-z0-9_])?|[0-9A-Fa-f:.]{2,45}"


@dataclass(frozen=True)
class HostSetting(Setting):
    """A name or IP address, without http:// or a port."""

    def clean(self, value: Any) -> Any:
        value = super().clean(value)
        if value and not re.fullmatch(HOST, value):
            raise BadSetting(self.name, "setting.host")
        return value.lower()
