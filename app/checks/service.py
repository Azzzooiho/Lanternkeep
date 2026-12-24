"""systemd service on this machine: running, stopped, or starting over and over?"""
from __future__ import annotations

import asyncio
import re

from app.checks.base import BadSetting, CheckType, Context, Result, Setting

HOUR, OFTEN = 3600, 3


async def ask(*words: str) -> tuple[int, str]:
    """systemctl, which may only be asked things here."""
    process = await asyncio.create_subprocess_exec("systemctl", *words, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.STDOUT, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
    try:
        async with asyncio.timeout(8):
            out, _ = await process.communicate()
    except BaseException:
        if process.returncode is None:
            process.kill()
        raise
    return process.returncode, out.decode(errors="replace")[:20000]


def restarts(context: Context, now_at: float) -> int:
    """How often it started again in the last hour, from a counter that goes back to zero now and then."""
    values = [v for _, v in context.past("restarts", HOUR)] + [now_at]
    return round(sum(max(0, b - a) if b >= a else b for a, b in zip(values, values[1:])))


class Service(CheckType):
    name = "service"
    settings = (Setting("unit", required=True),)
    section = "machine"

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9:_.@\\-]{0,200}", config["unit"]):
            raise BadSetting("unit", "setting.unit")
        return config

    async def run(self, config: dict, context: Context) -> Result:
        unit = config["unit"] if re.search(r"\.(service|timer|socket|mount|target|path)$", config["unit"]) else f"{config['unit']}.service"
        try:
            code, out = await ask("show", "--property=LoadState,ActiveState,SubState,NRestarts,Result", "--", unit)
        except OSError as exc:
            return Result("unknown", "service.no_systemd", {}, str(exc))
        found = dict(x.split("=", 1) for x in out.splitlines() if "=" in x)
        state, detail = found.get("ActiveState", ""), f"{found.get('ActiveState')} ({found.get('SubState')}), {found.get('Result')}"
        if code or not state:
            return Result("unknown", "service.no_systemd", {}, out[:300])
        if found["LoadState"] in ("not-found", "masked"):
            return Result("unknown", "service.missing", {"name": unit}, found["LoadState"])
        count = int(found["NRestarts"]) if found.get("NRestarts", "").isdigit() else 0
        numbers, again = {"restarts": (count, "")}, restarts(context, count)
        if found.get("SubState") == "auto-restart" or again >= OFTEN:
            return Result("down", "service.restarting", {"n": again}, detail, numbers)
        if state in ("active", "reloading"):
            return Result("ok", "service.ok", {}, detail, numbers)
        if state == "activating":
            return Result("degraded", "service.starting", {}, detail, numbers)
        return Result("down", "service.failed" if state == "failed" else "service.stopped", {}, detail, numbers)


CHECK = Service()
