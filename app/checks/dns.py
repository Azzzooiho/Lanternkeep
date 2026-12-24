"""DNS: does a name lead where it should?"""
from __future__ import annotations

import ipaddress
import re

from app.checks import net
from app.checks.base import BadSetting, CheckType, Context, HostSetting, Result, Setting


class Dns(CheckType):
    name = "dns"
    settings = (HostSetting("host", required=True), Setting("expect"), HostSetting("server", advanced=True))
    every = "5m"

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        for name in ("expect", "server"):
            try:
                config[name] = ", ".join(str(ipaddress.ip_address(x)) for x in re.split(r"[\s,]+", config[name]) if x)
            except ValueError:
                raise BadSetting(name, "setting.ip") from None
        if "," in config["server"]:
            raise BadSetting("server", "setting.ip")
        return config

    def target(self, config: dict) -> tuple[str, int] | None:
        return (config["server"], 53) if config["server"] else None

    async def run(self, config: dict, context: Context) -> Result:
        wanted, servers = set(filter(None, config["expect"].split(", "))), [config["server"]] if config["server"] else net.own_dns()
        if not servers:
            return Result("unknown", "dns.no_server")
        problem = ""
        for server in servers:
            try:
                found = await net.lookup(server, config["host"])
                if not found or any(":" in x for x in wanted):
                    found += await net.lookup(server, config["host"], six=True)
            except net.NoName as exc:
                if exc.code == 3:
                    return Result("down", "dns.no_name", {"name": config["host"]}, f"{server}: {exc}")
                problem = f"{server}: {exc}"
                continue
            except (TimeoutError, OSError, UnicodeError) as exc:
                problem = f"{server}: {type(exc).__name__}"
                continue
            shown = ", ".join(sorted(found)[:5])
            if not found:
                return Result("down", "dns.no_name", {"name": config["host"]}, server)
            if wanted and not wanted <= set(found):
                return Result("down", "dns.elsewhere", {"name": config["host"]}, f"{shown} ({server})")
            return Result("ok", "dns.ok", {"name": config["host"]}, f"{shown} ({server})")
        return Result("down", "dns.silent", {}, problem)


CHECK = Dns()
