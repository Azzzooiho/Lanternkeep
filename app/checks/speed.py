"""Speed test: downloads a file now and then and times it. Uses real data, so nothing adds it by itself."""
from __future__ import annotations

import asyncio
import time

import httpx

from app.checks import net
from app.checks.base import CheckType, Context, Result, Setting, address
from app.config import USER_AGENT

LONGEST = 15
URL = "https://speed.cloudflare.com/__down?bytes=25000000"
MEGABYTES = 25


def monthly(every: int, megabytes: int = MEGABYTES) -> float:
    """Gigabytes a month."""
    return 30 * 86400 / every * megabytes / 1000


class Speed(CheckType):
    name = "speed"
    settings = (Setting("url", "url", URL), Setting("megabytes", "number", MEGABYTES, low=1, high=500), Setting("least", "number", 0, low=0, high=100000))
    every = "1d"
    longest = 30 * 86400
    confirm = False  # a second try would cost as much data again
    limit = 40
    section = "network"

    def target(self, config: dict) -> tuple[str, int]:
        return address(config["url"])

    async def run(self, config: dict, context: Context) -> Result:
        host, port = self.target(config)
        got, most, first, last = 0, config["megabytes"] * 1_000_000, 0.0, 0.0
        try:
            ip = (await net.resolve(host, port))[0]
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=10) as client:
                async with client.stream("GET", httpx.URL(config["url"]).copy_with(host=ip, port=port), headers={"Host": host, "User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
                                         extensions={"sni_hostname": host}) as reply:
                    if reply.status_code != 200:
                        return Result("unknown", "speed.refused", {}, f"HTTP {reply.status_code}")
                    first = last = time.monotonic()
                    async for piece in reply.aiter_raw():
                        got, last = got + len(piece), time.monotonic()
                        if got >= most or last - first > LONGEST:
                            break
        except (*net.TROUBLE, asyncio.TimeoutError) as exc:
            return Result("unknown", "speed.no_answer", {}, type(exc).__name__)
        if got < 100_000 or last <= first:
            return Result("unknown", "speed.refused", {}, f"{got} bytes")
        speed = got * 8 / (last - first) / 1e6
        slow = speed < config["least"]
        return Result("degraded" if slow else "ok", "speed.slow" if slow else "speed.ok", {"speed": round(speed)}, f"{got / 1e6:.0f} MB in {last - first:.1f} s", {"speed": (speed, "Mbit/s")})


CHECK = Speed()
