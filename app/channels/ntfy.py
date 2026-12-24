"""ntfy: messages on your phone, through ntfy.sh or a server of your own. https://docs.ntfy.sh/publish/"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from app import tokens
from app.channels.base import Channel, Message, post, shorten
from app.checks.base import BadSetting, Setting

PRIORITY = {"down": 4, "degraded": 3, "ok": 3, "info": 3}


class Ntfy(Channel):
    name = "ntfy"
    settings = (Setting("url", "url", required=True), Setting("token"))

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        config["url"] = config["url"].rstrip("/")
        parts = urlsplit(config["url"])
        if parts.query or parts.fragment or not re.fullmatch(r"(/[^/]+)*/[A-Za-z0-9_-]{1,64}", parts.path):
            raise BadSetting("url", "channel.ntfy.bad_url")
        if tokens.clean(config["token"]) is None:
            raise BadSetting("token", "setting.token")
        return config

    async def send(self, config: dict, message: Message) -> None:
        root, topic = config["url"].rsplit("/", 1)
        body = {"topic": topic, "title": message.title[:200], "message": shorten(message.lines, 3500, lambda n: f"+ {n}") or message.title[:200],
                "priority": 2 if message.quiet else PRIORITY[message.mood]}
        await post(f"{root}/", body, {"Authorization": f"Bearer {config['token']}"} if config["token"] else None)


CHANNEL = Ntfy()
