"""Internet: tells a broken router, a broken connection and broken DNS apart, and measures delay and loss."""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import struct

from app.checks import net
from app.checks.base import BadSetting, CheckType, Context, HostSetting, Result
from app.contract import Item, Report
from app.homelab.machine import metric
from app.web import text

LOSSY, SLOW = 5, 300         # percent over ten minutes, and milliseconds


def router() -> str:
    """The address this machine sends everything to that isn't at home."""
    try:
        with open("/proc/net/route", encoding="ascii") as file:
            for line in file.readlines()[1:]:
                part = line.split()
                if part[1] == "00000000" and int(part[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(part[2], 16)))
    except (OSError, IndexError, ValueError):
        pass
    return ""


async def reach(ip: str, count: int) -> list[float]:
    """Ping, or a plain connection to the DNS port where pings aren't allowed."""
    try:
        return await net.ping(ip, count, 1.5)
    except net.NoPing:
        loop, took = asyncio.get_running_loop(), []
        for _ in range(count):
            started = loop.time()
            try:
                async with asyncio.timeout(1.5):
                    _, writer = await asyncio.open_connection(ip, 53)
                writer.close()
                took.append((loop.time() - started) * 1000)
            except ConnectionRefusedError:
                took.append((loop.time() - started) * 1000)  # a "no" is an answer too
            except (OSError, TimeoutError):
                pass
        return took


async def answers(servers: list[str], name: str) -> bool:
    for server in servers:
        try:
            await net.lookup(server, name, timeout=2)
            return True
        except net.NoName as exc:
            if exc.code == 3:
                return True
        except (OSError, TimeoutError, UnicodeError):
            continue
    return False


class Internet(CheckType):
    name = "internet"
    settings = (HostSetting("first", default="1.1.1.1", advanced=True), HostSetting("second", default="9.9.9.9", advanced=True), HostSetting("name", default="example.com", advanced=True))
    every = "30s"
    reports = True
    section = "network"

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        for name in ("first", "second"):  # addresses, not names, or broken DNS would look like broken internet
            try:
                config[name] = str(ipaddress.ip_address(config[name]))
            except ValueError:
                raise BadSetting(name, "setting.ip") from None
        return config

    def targets(self, config: dict) -> list[tuple[str, int]]:
        return [(config["first"], 0), (config["second"], 0)]

    async def run(self, config: dict, context: Context) -> Result:
        outside, home, count = (config["first"], config["second"]), router(), 3
        if not all(net.allowed(ip) for ip in outside):
            return Result("unknown", "web.forbidden", {"host": ""})
        one, two, near = await asyncio.gather(reach(outside[0], count), reach(outside[1], count), reach(home, 2) if home else asyncio.sleep(0, []))
        own, public = await asyncio.gather(answers(net.own_dns(), config["name"]), answers(list(outside), config["name"]))
        up = bool(one or two or public)
        # If only one of the two doesn't answer, that is its own problem, so the better one counts.
        best = max((one, two), key=len)
        lost = 100 - len(best) / count * 100 if up else 100
        delay = sorted(best)[len(best) // 2] if best else None
        past = [v for _, v in context.past("loss", 600)] + [lost]
        loss = sum(past) / len(past) if len(past) >= 5 else 0
        items = []
        if home:
            # Some routers never answer pings. That is only a problem when nothing else works either.
            items.append(Item("router", text.t("internet.router"), "ok" if near or up else "down", key="internet.router_ok" if near else "internet.router_quiet" if up else "internet.router_down"))
        if up:
            bad = "internet.lossy" if loss >= LOSSY else "internet.slow" if delay and delay > SLOW else ""
            items.append(Item("connection", text.t("internet.connection"), "degraded" if bad else "ok", key=bad or "internet.up", args={"loss": round(loss), "ms": round(delay or 0)}))
            items.append(Item("dns", text.t("internet.dns"), "ok" if own else "down", key="internet.dns_ok" if own else "internet.dns_down" if public else "internet.dns_all_down"))
        else:
            items.append(Item("connection", text.t("internet.connection"), "down", key="internet.down" if near else "internet.down_router" if home else "internet.down_all"))
            items.append(Item("dns", text.t("internet.dns"), "unknown", key="contract.no_news"))
        numbers = {"loss": (lost, "%"), **({"delay": (delay, "ms")} if delay is not None else {})}
        metrics = tuple(metric(k, round(v, 1), unit) for k, (v, unit) in numbers.items())
        detail = f"{outside[0]}: {len(one)} of {count}, {outside[1]}: {len(two)} of {count}, {home or 'no router'}: {len(near)} of 2"
        # The parts carry the status. This check itself only says that it could measure.
        return Result("ok", "internet.measured", {}, detail, numbers, report=Report("", "", "ok", checks=tuple(items), metrics=metrics))


CHECK = Internet()
