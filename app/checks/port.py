"""Port: does something accept connections there? Nothing is sent."""
from __future__ import annotations

import asyncio

from app.checks import net
from app.checks.base import CheckType, Context, HostSetting, Result, Setting


class Port(CheckType):
    name = "port"
    settings = (HostSetting("host", required=True), Setting("port", "number", required=True, low=1, high=65535), Setting("timeout", "number", 5, low=1, high=15, advanced=True))

    def target(self, config: dict) -> tuple[str, int]:
        return config["host"], config["port"]

    async def run(self, config: dict, context: Context) -> Result:
        loop, args = asyncio.get_running_loop(), {"n": config["port"]}
        started, detail = loop.time(), ""
        try:
            async with asyncio.timeout(config["timeout"]):
                for ip in await net.resolve(*self.target(config)):
                    try:
                        _, writer = await asyncio.open_connection(ip, config["port"])
                    except OSError as exc:
                        detail = str(exc)[:200]
                        continue
                    took = round((loop.time() - started) * 1000)
                    writer.close()
                    return Result("ok", "port.ok", {"port": config["port"], "ms": took}, f"{took} ms", {"response": (took, "ms")})
        except TimeoutError:
            return Result("down", "port.timeout", args, f"No answer within {config['timeout']} s")
        except (net.NoAddress, net.Forbidden) as exc:
            return net.failed(exc, config["host"], config["timeout"])
        return Result("down", "port.closed", args, detail)


CHECK = Port()
