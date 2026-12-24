"""Careful networking shared by the checks: only the approved address, no surprises from the other side."""
from __future__ import annotations

import asyncio
import ipaddress
import socket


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
