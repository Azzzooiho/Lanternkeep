"""This machine: the one the app itself runs on. Asks Linux directly, so nothing has to be installed."""
from __future__ import annotations

import asyncio

from app.checks import service
from app.checks.base import CheckType, Context, Result, Setting
from app.homelab import machine

LIMITS = (Setting("disk_warn", "number", 85, low=1, high=100, advanced=True), Setting("disk_full", "number", 95, low=1, high=100, advanced=True),
          Setting("hot", "number", 85, low=20, high=120, advanced=True))


class ThisMachine(CheckType):
    name = "machine"
    settings = LIMITS
    reports = True
    section = "machine"

    def __init__(self):
        self._times: tuple[float, float] | None = None

    async def run(self, config: dict, context: Context) -> Result:
        found = await asyncio.to_thread(machine.own)
        if not self._times:
            self._times = machine.cpu_times()
            await asyncio.sleep(1)
        now = machine.cpu_times()
        found.cpu, self._times = machine.busy_share(self._times, now), now
        try:
            code, out = await service.ask("list-units", "--state=failed", "--plain", "--no-legend", "--no-pager")
            found.failed = [x.split()[0] for x in out.splitlines() if x.strip()] if code == 0 else None
        except OSError:
            pass  # no systemd here
        return machine.judge(found, context, config)


CHECK = ThisMachine()
