"""Careful networking shared by the checks: only the approved address, no surprises from the other side."""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.checks.base import Result, address
from app.config import USER_AGENT


class NoAddress(Exception):
    """The name can't be looked up."""


class Forbidden(Exception):
    """The name leads to an address that is never contacted."""


def allowed(ip: str) -> bool:
    """Your own networks and the internet, but not addresses with a special meaning, such as cloud metadata."""
    found = ipaddress.ip_address(ip.split("%")[0])
    found = getattr(found, "ipv4_mapped", None) or found
    return not (found.is_link_local or found.is_multicast or found.is_unspecified or
                (found.is_reserved and not found.is_loopback))


async def resolve(host: str, port: int) -> list[str]:
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise NoAddress(str(exc)) from exc
    # IPv4 first: many homes have IPv6 names without a working IPv6 connection.
    ips = [a[4][0] for a in sorted(found, key=lambda a: a[0] != socket.AF_INET)]
    ips = list(dict.fromkeys(ips))
    if not ips:
        raise NoAddress(host)
    good = [ip for ip in ips if allowed(ip)]
    if not good:
        raise Forbidden(ips[0])
    return good[:2]


@dataclass(frozen=True)
class Reply:
    code: int
    body: bytes
    took: int          # milliseconds until it started to answer
    more: bool         # there was more than we wanted to read


async def fetch(url: str, timeout: float, most: int, headers: dict | None = None, any_certificate: bool = False, method: str = "GET") -> Reply:
    """Open one address, without following it anywhere else. Reads at most `most` bytes."""
    parts = urlsplit(url)
    host, port = address(url)
    name, problem = f"[{host}]" if ":" in host else host, None
    headers = {"Host": name if parts.port is None else f"{name}:{port}", "User-Agent": USER_AGENT,
               "Accept-Encoding": "identity", "Accept": "*/*", "Connection": "close", **(headers or {})}
    started = time.monotonic()
    async with asyncio.timeout(timeout):
        for ip in await resolve(host, port):
            # Contact the address that was checked, so the name can't lead somewhere else a moment later.
            target = httpx.URL(url).copy_with(host=ip, port=port, fragment=None)
            # trust_env=False: a proxy set on the machine must not see or change these requests.
            async with httpx.AsyncClient(verify=not any_certificate, trust_env=False, follow_redirects=False, timeout=timeout) as client:
                try:
                    async with client.stream(method, target, headers=headers,
                                             extensions={"sni_hostname": host} if parts.scheme == "https" else {}) as reply:
                        took, body = round((time.monotonic() - started) * 1000), b""
                        if most:
                            async for piece in reply.aiter_raw():  # raw: never unpack what a stranger compressed
                                body += piece
                                if len(body) > most:
                                    break
                        return Reply(reply.status_code, body[:most], took, len(body) > most)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    problem = exc
    raise problem


def failed(exc: Exception, host: str, timeout: float) -> Result:
    """What it means for a check that `fetch` couldn't get an answer."""
    if isinstance(exc, TimeoutError):
        return Result("down", "web.timeout", {"n": timeout}, f"No complete answer within {timeout} s")
    if isinstance(exc, NoAddress):
        return Result("unknown", "web.no_name", {"host": host}, str(exc))
    if isinstance(exc, Forbidden):
        return Result("unknown", "web.forbidden", {"host": host}, str(exc))
    cause: BaseException | None = exc
    while cause and not isinstance(cause, ssl.SSLError):
        cause = cause.__cause__ or cause.__context__
    detail = f"{type(exc).__name__}: {str(exc)[:200]}"
    if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
        return Result("degraded", "web.certificate", {}, detail)
    return Result("down", "web.refused" if isinstance(exc, httpx.ConnectError) else "web.broken", {}, detail)


TROUBLE = (TimeoutError, NoAddress, Forbidden, httpx.RequestError)
