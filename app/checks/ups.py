"""UPS, through Network UPS Tools. Only asks; it never logs in or sends a command."""
from __future__ import annotations

import asyncio
import re

from app.checks import net
from app.checks.base import BadSetting, CheckType, Context, HostSetting, Result, Setting
from app.contract import Item, Report
from app.homelab.machine import metric
from app.web import text


async def variables(ip: str, port: int, name: str) -> dict[str, str]:
    """Everything the UPS tells. Raises ValueError with NUT's own error word."""
    reader, writer = await asyncio.open_connection(ip, port, limit=8192)
    try:
        writer.write(f"LIST VAR {name}\n".encode())
        await writer.drain()
        found: dict[str, str] = {}
        for _ in range(500):
            line = (await reader.readline()).decode("utf-8", "replace").strip()
            if line.startswith("ERR"):
                raise ValueError(line[4:60])
            if not line or line.startswith("END LIST"):
                break
            if part := re.fullmatch(r'VAR \S+ (\S+) "(.*)"', line):
                found[part[1]] = part[2]
        return found
    finally:
        writer.close()


class Ups(CheckType):
    name = "ups"
    settings = (HostSetting("host", default="127.0.0.1"), Setting("ups", required=True), Setting("port", "number", 3493, low=1, high=65535, advanced=True))
    every = "20s"
    reports = True
    section = "machine"

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", config["ups"]):
            raise BadSetting("ups", "setting.ups")
        return config

    def target(self, config: dict) -> tuple[str, int]:
        return config["host"], config["port"]

    async def run(self, config: dict, context: Context) -> Result:
        try:
            async with asyncio.timeout(8):
                found = await variables((await net.resolve(*self.target(config)))[0], config["port"], config["ups"])
        except (TimeoutError, OSError) as exc:
            return Result("unknown", "ups.no_server", {}, type(exc).__name__)
        except (net.NoAddress, net.Forbidden) as exc:
            return net.failed(exc, config["host"], 8)
        except ValueError as exc:
            return Result("unknown", "ups.no_ups" if str(exc) == "UNKNOWN-UPS" else "ups.no_data", {}, str(exc))
        state = found.get("ups.status", "").split()
        if not {"OL", "OB"} & set(state):
            return Result("unknown", "ups.no_data", {}, " ".join(state))

        def number(key: str) -> float | None:
            try:
                return float(found[key])
            except (KeyError, ValueError):
                return None
        charge, left, load = number("battery.charge"), number("battery.runtime"), number("ups.load")
        numbers = [metric(id_, value, unit, high) for id_, value, unit, high in (
            ("battery", charge, "%", 100), ("runtime", None if left is None else round(left / 60), text.t("unit.minutes"), None), ("load", load, "%", 100)) if value is not None]
        worn = "RB" in state
        items = (Item("battery", text.t("machine.battery"), "degraded" if worn else "ok", key="ups.battery_old" if worn else "ups.battery_ok"),)
        report = Report("", "", "degraded" if worn else "ok", version=found.get("ups.model", "")[:60], checks=items, metrics=tuple(numbers))
        on_battery = "OB" in state
        key = "ups.low" if on_battery and "LB" in state else "ups.battery" if on_battery else "ups.ok"
        return Result("down" if on_battery else "ok", key, {}, " ".join(state), report=report, facts={"on_battery": on_battery})


CHECK = Ups()
