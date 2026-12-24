"""Web page: does it answer, with the right status and text, and quickly enough?"""
from __future__ import annotations

import asyncio
import re
import ssl
import time
from urllib.parse import urlsplit

import httpx

from app.checks import net
from app.checks.base import BadSetting, CheckType, Context, Result, Setting, address
from app.config import USER_AGENT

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
        host, port = self.target(config)
        try:
            async with asyncio.timeout(config["timeout"]):
                return await self._ask(config, host, port)
        except TimeoutError:
            return Result("down", "web.timeout", {"n": config["timeout"]}, f"No complete answer within {config['timeout']} s")
        except net.NoAddress as exc:
            return Result("unknown", "web.no_name", {"host": host}, str(exc))
        except net.Forbidden as exc:
            return Result("unknown", "web.forbidden", {"host": host}, str(exc))
        except httpx.RequestError as exc:
            cause: BaseException | None = exc
            while cause and not isinstance(cause, ssl.SSLError):
                cause = cause.__cause__ or cause.__context__
            detail = f"{type(exc).__name__}: {str(exc)[:200]}"
            if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
                return Result("degraded", "web.certificate", {}, detail)
            return Result("down", "web.refused" if isinstance(exc, httpx.ConnectError) else "web.broken", {}, detail)

    async def _ask(self, config: dict, host: str, port: int) -> Result:
        parts, problem = urlsplit(config["url"]), None
        name = f"[{host}]" if ":" in host else host
        headers = {"Host": name if parts.port is None else f"{name}:{port}", "User-Agent": USER_AGENT,
                   "Accept-Encoding": "identity", "Accept": "*/*", "Connection": "close"}
        started = time.monotonic()
        for ip in await net.resolve(host, port):
            # Contact the address that was checked, so the name can't lead somewhere else a moment later.
            url = httpx.URL(config["url"]).copy_with(host=ip, port=port, fragment=None)
            # trust_env=False: a proxy set on the machine must not see or change these requests.
            async with httpx.AsyncClient(verify=not config["any_certificate"], trust_env=False, follow_redirects=False,
                                         timeout=config["timeout"]) as client:
                try:
                    async with client.stream("GET", url, headers=headers,
                                             extensions={"sni_hostname": host} if parts.scheme == "https" else {}) as reply:
                        took = round((time.monotonic() - started) * 1000)
                        return await self._judge(config, reply, took)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    problem = exc
        raise problem

    async def _judge(self, config: dict, reply: httpx.Response, took: int) -> Result:
        numbers = {"response": (took, "ms")}
        detail = f"HTTP {reply.status_code} in {took} ms"
        if not accepted(config["codes"], reply.status_code):
            busy = reply.status_code in (502, 503, 504)
            return Result("down", "web.busy" if busy else "web.code", {"code": reply.status_code}, detail, numbers)
        if config["text"]:
            body = b""
            async for chunk in reply.aiter_raw():  # raw: never unpack what a stranger compressed
                body += chunk
                if len(body) >= MOST:
                    break
            if config["text"] not in body[:MOST].decode("utf-8", "replace"):
                return Result("down", "web.no_text", {"text": config["text"]}, detail, numbers)
        if took > config["slow_ms"]:
            return Result("degraded", "web.slow", {"n": round(took / 1000, 1)}, detail, numbers)
        return Result("ok", "web.ok", {"n": took}, detail, numbers)


CHECK = Web()
