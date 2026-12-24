"""Web page: does it answer, with the right status and text, and quickly enough?"""
from __future__ import annotations

import re

from app.checks import net
from app.checks.base import BadSetting, CheckType, Context, Result, Setting, address

MOST = 256 * 1024  # bytes read while looking for the expected text


def accepted(expect: str, code: int) -> bool:
    return any(int(low) <= code <= int(high or low) for low, high in re.findall(r"(\d{3})(?:-(\d{3}))?", expect))


class Web(CheckType):
    name = "web"
    settings = (
        Setting("url", "url", required=True),
        Setting("text"),
        Setting("slow_ms", "number", 3000, low=50, high=30000, advanced=True),
        Setting("timeout", "number", 10, low=1, high=30, advanced=True),
        Setting("codes", default="200-399", advanced=True),
        Setting("any_certificate", "yes", False, advanced=True),
    )
    limit = 35

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        if not re.fullmatch(r"\s*[1-5]\d\d(-[1-5]\d\d)?(\s*,\s*[1-5]\d\d(-[1-5]\d\d)?)*\s*", config["codes"]):
            raise BadSetting("codes", "setting.codes")
        return config

    def target(self, config: dict) -> tuple[str, int]:
        return address(config["url"])

    async def run(self, config: dict, context: Context) -> Result:
        try:
            reply = await net.fetch(config["url"], config["timeout"], MOST if config["text"] else 0, any_certificate=config["any_certificate"])
        except net.TROUBLE as exc:
            return net.failed(exc, self.target(config)[0], config["timeout"])
        numbers, detail = {"response": (reply.took, "ms")}, f"HTTP {reply.code} in {reply.took} ms"
        if not accepted(config["codes"], reply.code):
            return Result("down", "web.busy" if reply.code in (502, 503, 504) else "web.code", {"code": reply.code}, detail, numbers)
        if config["text"] and config["text"] not in reply.body.decode("utf-8", "replace"):
            return Result("down", "web.no_text", {"text": config["text"]}, detail, numbers)
        if reply.took > config["slow_ms"]:
            return Result("degraded", "web.slow", {"n": round(reply.took / 1000, 1)}, detail, numbers)
        return Result("ok", "web.ok", {"n": reply.took}, detail, numbers)


CHECK = Web()
