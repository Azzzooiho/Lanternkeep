"""Heartbeat: a script or scheduled job calls a private link when it finishes. Notices when a call is late."""
from __future__ import annotations

from app.checks.base import CheckType, Context, Result, Setting, seconds


class Heartbeat(CheckType):
    name = "heartbeat"
    settings = (
        Setting("period", "duration", "1d", required=True, low=60, high=60 * 86400),
        Setting("grace", "duration", "1h", low=0, high=30 * 86400),
    )
    fixed_every = 15
    confirm = False  # a call can't be tried again

    async def run(self, config: dict, context: Context) -> Result:
        beat, now = context.beat, context.now
        if not beat:
            return Result("unknown", "heartbeat.no_link")
        if not beat["at"]:
            return Result("unknown", "heartbeat.waiting")
        good = beat["at"] if beat["status"] == "ok" else None
        room = seconds(config["period"]) + seconds(config["grace"])
        if now > beat["at"] + room:
            due = beat["at"] + seconds(config["period"]) / 2
            if any(end >= due and start <= beat["at"] + room and now <= end + room for start, end in context.gaps):
                # Nobody was listening around the time it should have called.
                return Result("unknown", "heartbeat.missed_maybe", {"at": beat["at"]}, good_at=good)
            return Result("down", "heartbeat.late", {"at": beat["at"]}, good_at=good)
        if beat["status"] != "ok":
            return Result(beat["status"], f"heartbeat.said_{beat['status']}", {"at": beat["at"]})
        return Result("ok", "heartbeat.ok", {"at": beat["at"]}, good_at=good)


CHECK = Heartbeat()
