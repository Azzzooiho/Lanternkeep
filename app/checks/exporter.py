"""Another machine, through node_exporter: a widely used read-only program that Debian has a package for."""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit, urlunsplit

from app.checks import net
from app.checks.base import CheckType, Context, Result, Setting, address
from app.checks.machine import LIMITS
from app.homelab import machine

MOST = 3_000_000


def page_of(url: str) -> str:
    parts = urlsplit(url)
    return url if parts.path not in ("", "/") else urlunsplit((parts.scheme, parts.netloc, "/metrics", "", ""))


class Exporter(CheckType):
    name = "exporter"
    settings = (Setting("url", "url", required=True), *LIMITS)
    reports = True
    section = "machine"

    def __init__(self):
        self._times: dict[str, tuple[float, float]] = {}

    def target(self, config: dict) -> tuple[str, int]:
        return address(config["url"])

    async def run(self, config: dict, context: Context) -> Result:
        url = page_of(config["url"])
        for again in (False, True):
            try:
                reply = await net.fetch(url, 8, MOST)
            except net.TROUBLE as exc:
                return net.failed(exc, self.target(config)[0], 8)
            detail = f"HTTP {reply.code} in {reply.took} ms"
            if reply.code != 200:
                return Result("unknown", "exporter.not_found", {}, detail)
            found, times = await asyncio.to_thread(machine.from_exporter, reply.body.decode("utf-8", "replace"))
            if not found.memory and not times[1]:
                return Result("unknown", "exporter.not_found", {}, detail)
            before = self._times.get(url)
            self._times[url] = times
            if before or again:
                break
            await asyncio.sleep(1)  # processor use is only known between two moments
        found.cpu = machine.busy_share(before, times) if before else None
        return machine.judge(found, context, config)


CHECK = Exporter()
