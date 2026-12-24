"""Docker container. Reads a small file that root's helper writes, because whoever can talk to Docker controls the machine."""
from __future__ import annotations

import json
from pathlib import Path

from app.checks.base import BadSetting, CheckType, Context, Result, Setting
from app.checks.service import OFTEN, restarts
from app.config import PRODUCT_NAME

FILE = Path(f"/run/{PRODUCT_NAME.lower()}-docker/containers.json")
OLD = 150


def read(now: int) -> list[dict] | str:
    """The containers, or why they aren't known."""
    try:
        with FILE.open("rb") as file:
            data = json.loads(file.read(2_000_000))
        age, found = now - int(data["at"]), [c for c in data["containers"] if isinstance(c, dict) and isinstance(c.get("name"), str)]
    except FileNotFoundError:
        return "docker.no_file"
    except (OSError, ValueError, KeyError, TypeError):
        return "docker.unreadable"
    return "docker.old" if age > OLD else found


class Docker(CheckType):
    name = "docker"
    settings = (Setting("container", required=True),)
    section = "machine"

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        config["container"] = config["container"].lstrip("/")
        if len(config["container"]) > 200:
            raise BadSetting("container", "setting.long", n=200)
        return config

    async def run(self, config: dict, context: Context) -> Result:
        found = read(context.now)
        if isinstance(found, str):
            return Result("unknown", found)
        one = next((c for c in found if c["name"].lstrip("/") == config["container"]), None)
        if not one:
            return Result("down", "docker.missing", {"name": config["container"]})
        state, health, count = str(one.get("state")), str(one.get("health") or ""), one.get("restarts") if type(one.get("restarts")) is int else 0
        numbers, again = {"restarts": (count, "")}, restarts(context, count)
        detail = f"{state}, health: {health or 'no check'}, exit code {one.get('exit')}, restarts: {count}"
        if state == "restarting" or again >= OFTEN:
            return Result("down", "docker.restarting", {"n": again}, detail, numbers)
        if state != "running":
            return Result("down", "docker.paused" if state == "paused" else "docker.stopped", {}, detail, numbers)
        if health == "unhealthy":
            return Result("down", "docker.unhealthy", {}, detail, numbers)
        return Result("ok", "docker.starting" if health == "starting" else "docker.ok", {}, detail, numbers)


CHECK = Docker()
