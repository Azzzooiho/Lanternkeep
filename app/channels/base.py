"""What every way of sending alerts has in common. A new one is one file in this folder, plus its words in locales/."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.checks import net
from app.checks.base import BadSetting, Setting, address
from app.config import USER_AGENT

logging.getLogger("httpx").setLevel(logging.WARNING)  # it would write private links to the log


@dataclass(frozen=True)
class Message:
    """Already in words. Never holds addresses, private links or secrets."""
    title: str
    lines: tuple[str, ...] = ()
    mood: str = "info"          # down, degraded, ok or info
    quiet: bool = False         # arrive without a sound


class NotSent(Exception):
    """`unsure`: it may have arrived, so it must not be sent again. `lasting`: trying again soon is no use."""

    def __init__(self, code: str, unsure: bool = False, lasting: bool = False, wait: int = 0):
        super().__init__(code)
        self.code, self.unsure, self.lasting, self.wait = code, unsure, lasting, wait


class Channel:
    name = ""
    settings: tuple[Setting, ...] = ()       # all of them are treated as secrets

    def clean(self, given: dict) -> dict:
        return {s.name: s.clean(given.get(s.name)) for s in self.settings}

    async def send(self, config: dict, message: Message) -> None:
        """Raises NotSent unless the service confirmed it."""
        raise NotImplementedError


async def post(url: str, body: dict, headers: dict | None = None) -> None:
    """Send once and sort out what happened. Never puts the address in an error: it is a secret."""
    parts = urlsplit(url)
    try:
        host, port = address(url)
        async with asyncio.timeout(10):
            ips = await net.resolve(host, port)
    except (TimeoutError, net.NoAddress):
        raise NotSent("offline") from None
    except (net.Forbidden, BadSetting):
        raise NotSent("refused", lasting=True) from None
    name = f"[{host}]" if ":" in host else host
    headers = {"Host": name if parts.port is None else f"{name}:{port}", "User-Agent": USER_AGENT, **(headers or {})}
    reply = None
    for ip in ips:
        try:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(20, connect=8)) as client:
                async with client.stream("POST", httpx.URL(url).copy_with(host=ip, port=port), json=body, headers=headers,
                                         extensions={"sni_hostname": host} if parts.scheme == "https" else {}) as reply:
                    break
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
        except (httpx.HTTPError, TimeoutError):  # it left, but no answer came back
            raise NotSent("unsure", unsure=True) from None
    if reply is None:
        raise NotSent("offline")
    code = reply.status_code
    if code in (200, 204):
        return
    if code == 429:
        raise NotSent("busy", wait=_seconds(reply.headers.get("retry-after")))
    if code == 504:
        raise NotSent("unsure", unsure=True)
    if code >= 500:
        raise NotSent("server")
    raise NotSent("refused" if code in (401, 403, 404) else "rejected", lasting=True)


def _seconds(value: str | None) -> int:
    try:
        return max(1, min(3600, round(float(value or 60))))
    except ValueError:
        return 60


def shorten(lines: tuple[str, ...], limit: int, more) -> str:
    """As many whole lines as fit in `limit` bytes. `more` says how many were left out."""
    text = ""
    for i, line in enumerate(lines):
        new = f"{text}\n{line}" if text else line
        if len(new.encode()) > limit:
            return f"{text}\n{more(len(lines) - i)}" if text else line.encode()[:limit].decode(errors="ignore")
        text = new
    return text
