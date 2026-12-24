"""Discord, through a webhook. https://docs.discord.com/developers/resources/webhook"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from app.channels.base import Channel, Message, post, shorten
from app.checks.base import BadSetting, Setting

COLOURS = {"down": 0xD9483B, "degraded": 0xE59A2E, "ok": 0x3FA873, "info": 0x4C7FC4}
WITHOUT_SOUND = 1 << 12


def plain(text: str) -> str:
    """Names and messages are other people's text: stop Discord reading them as formatting, links or mentions."""
    return re.sub(r"([\\`*_~|>\[\]()#<@:-])", r"\\\1", text)


class Discord(Channel):
    name = "discord"
    settings = (Setting("url", "url", required=True),)

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        parts = urlsplit(config["url"])
        if not (parts.scheme == "https" and parts.hostname in ("discord.com", "discordapp.com") and parts.port in (None, 443)
                and re.fullmatch(r"/api/(v\d+/)?webhooks/\d+/[\w-]+/?", parts.path)):
            raise BadSetting("url", "channel.discord.bad_url")
        return {"url": f"https://discord.com{parts.path.rstrip('/')}"}

    async def send(self, config: dict, message: Message) -> None:
        embed = {"title": plain(message.title)[:250], "description": shorten(tuple(plain(x) for x in message.lines), 3500, lambda n: f"+ {n}"),
                 "color": COLOURS[message.mood]}
        # wait=true: only then Discord tells whether the message was really posted.
        await post(f"{config['url']}?wait=true", {"embeds": [embed], "allowed_mentions": {"parse": []}, **({"flags": WITHOUT_SOUND} if message.quiet else {})})


CHANNEL = Discord()
