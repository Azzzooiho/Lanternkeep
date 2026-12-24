"""Backup age: is the newest file in a folder on this machine recent, and not suspiciously small? Never opens a file."""
from __future__ import annotations

import asyncio
import fnmatch
import os
import stat

from app.checks.base import BadSetting, CheckType, Context, Result, Setting, seconds
from app.web import text

MOST = 20000


def newest(folder: str, pattern: str) -> tuple[int, int] | None:
    """When the newest matching file was changed, and its size."""
    best, looked = None, 0
    for one in os.scandir(folder):
        looked += 1
        if looked > MOST:
            break
        if fnmatch.fnmatch(one.name, pattern):
            try:
                info = one.stat()
            except FileNotFoundError:  # just deleted, or a link to something that is gone
                continue
            if (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)) and (best is None or info.st_mtime > best[0]):
                best = (int(info.st_mtime), info.st_size if stat.S_ISREG(info.st_mode) else -1)
    return best


class Backup(CheckType):
    name = "backup"
    settings = (Setting("folder", required=True), Setting("pattern", default="*"), Setting("age", "duration", "2d", low=3600, high=365 * 86400),
                Setting("smallest", "number", 1, low=0, high=1_000_000_000, advanced=True))
    every = "15m"
    section = "machine"

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        if not config["folder"].startswith("/") or ".." in config["folder"].split("/"):
            raise BadSetting("folder", "setting.folder")
        return config

    async def run(self, config: dict, context: Context) -> Result:
        try:
            found = await asyncio.to_thread(newest, config["folder"], config["pattern"])
        except FileNotFoundError:
            return Result("unknown", "backup.no_folder")
        except OSError as exc:
            return Result("unknown", "backup.no_access", {}, type(exc).__name__)
        if not found:
            return Result("down", "backup.none")
        at, size = min(found[0], context.now), found[1]
        args, detail = {"at": at}, "" if size < 0 else f"{text.amount(round(size / 1e6, 2))} MB"
        if context.now - at > seconds(config["age"]):
            return Result("down", "backup.old", args, detail, good_at=at)
        if 0 <= size < config["smallest"] * 1000:
            return Result("degraded", "backup.small", args, detail)
        return Result("ok", "backup.ok", args, detail, good_at=at)


CHECK = Backup()
