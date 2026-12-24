"""Ping: does a machine answer at all, and how quickly?"""
from __future__ import annotations

from app.checks import net
from app.checks.base import CheckType, Context, HostSetting, Result, Setting


class Ping(CheckType):
    name = "ping"
    settings = (HostSetting("host", required=True), Setting("slow_ms", "number", 500, low=1, high=10000, advanced=True))

    def target(self, config: dict) -> tuple[str, int]:
        return config["host"], 0

    async def run(self, config: dict, context: Context) -> Result:
        try:
            took = await net.ping((await net.resolve(config["host"], 0))[0])
        except net.NoPing as exc:
            return Result("unknown", "ping.not_allowed", {}, str(exc))
        except (net.NoAddress, net.Forbidden) as exc:
            return net.failed(exc, config["host"], 2)
        if not took:
            return Result("down", "ping.silent")
        middle = sorted(took)[len(took) // 2]
        slow = middle > config["slow_ms"]
        return Result("degraded" if slow else "ok", "ping.slow" if slow else "ping.ok", {"ms": round(middle, 1)}, f"{len(took)} of 3 answered", {"response": (middle, "ms")})


CHECK = Ping()
