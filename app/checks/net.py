"""Careful networking shared by the checks: only the approved address, no surprises from the other side."""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import os
import socket
import ssl
import struct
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


async def fetch(url: str, timeout: float, most: int, headers: dict | None = None, any_certificate: bool = False, method: str = "GET",
                trust: ssl.SSLContext | None = None) -> Reply:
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
            async with httpx.AsyncClient(verify=trust or not any_certificate, trust_env=False, follow_redirects=False, timeout=timeout) as client:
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


# --- certificates -----------------------------------------------------------------------------------


async def certificate(host: str, port: int, timeout: float, verify: bool = False) -> bytes:
    """The certificate a server shows. Nothing else is sent to it."""
    trust = ssl.create_default_context()
    if not verify:
        trust.check_hostname, trust.verify_mode = False, ssl.CERT_NONE
    async with asyncio.timeout(timeout):
        problem: Exception | None = None
        for ip in await resolve(host, port):
            try:
                _, writer = await asyncio.open_connection(ip, port, ssl=trust, server_hostname=host)
            except ssl.SSLError:
                raise
            except OSError as exc:
                problem = exc
                continue
            found = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
            writer.close()
            return found
    raise problem or NoAddress(host)


def fingerprint(der: bytes) -> str:
    """The way Proxmox shows it: AB:CD:..."""
    return ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest())


def only(der: bytes) -> ssl.SSLContext:
    """Trust exactly this certificate and nothing else. For servers that made their own."""
    trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    trust.check_hostname = False  # the certificate itself was confirmed, whatever name is in it
    trust.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    trust.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))
    return trust


# --- ping -------------------------------------------------------------------------------------------


class NoPing(Exception):
    """This system doesn't let ordinary programs send a ping."""


async def ping(ip: str, count: int = 3, timeout: float = 2, pause: float = 0.2) -> list[float]:
    """How many milliseconds each answer took. Lost ones are missing."""
    six = ":" in ip
    try:
        sock = socket.socket(socket.AF_INET6 if six else socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMPV6 if six else socket.IPPROTO_ICMP)
    except PermissionError as exc:
        raise NoPing(str(exc)) from exc
    loop, took, word = asyncio.get_running_loop(), [], os.urandom(8)
    with sock:
        sock.setblocking(False)
        for number in range(count):
            body = struct.pack("!BBHHH", 128 if six else 8, 0, 0, 0, number) + word
            if not six:
                total = sum(struct.unpack(f"!{len(body) // 2}H", body))
                total = (total >> 16) + (total & 0xFFFF)
                body = body[:2] + struct.pack("!H", ~(total + (total >> 16)) & 0xFFFF) + body[4:]
            started = loop.time()
            try:
                async with asyncio.timeout(timeout):
                    await loop.sock_sendto(sock, body, (ip, 0))
                    while True:
                        reply = await loop.sock_recv(sock, 512)
                        if len(reply) >= 16 and reply[0] in (0, 129) and reply[6:16] == struct.pack("!H", number) + word:
                            took.append((loop.time() - started) * 1000)
                            break
            except (TimeoutError, OSError):
                pass  # lost, or the network says it can't be reached
            if number < count - 1:
                await asyncio.sleep(pause)
    return took


# --- names ------------------------------------------------------------------------------------------


def own_dns() -> list[str]:
    """The name servers this machine uses."""
    try:
        with open("/etc/resolv.conf", encoding="utf-8", errors="replace") as file:
            return [x.split()[1].split("%")[0] for x in file if x.startswith("nameserver") and len(x.split()) > 1][:3]
    except OSError:
        return []


DNS_PORT = 53


class NoName(Exception):
    """The name server answered that this name doesn't exist, or that it failed. `code` is its answer."""

    def __init__(self, code: int):
        super().__init__(f"answer code {code}")
        self.code = code


class _Ask(asyncio.DatagramProtocol):
    def __init__(self, want: bytes):
        self.want, self.answer = want, asyncio.get_running_loop().create_future()

    def datagram_received(self, data, addr):
        if data[:2] == self.want and len(data) >= 12 and not self.answer.done():
            self.answer.set_result(data)

    def error_received(self, exc):
        if not self.answer.done():
            self.answer.set_exception(exc)


async def lookup(server: str, name: str, six: bool = False, timeout: float = 3) -> list[str]:
    """Ask one name server for the addresses of a name. Raises NoName, TimeoutError or OSError."""
    number = os.urandom(2)
    query = number + struct.pack("!HHHHH", 0x0100, 1, 0, 0, 0)
    for part in name.rstrip(".").encode("idna").split(b"."):
        query += bytes([len(part)]) + part
    query += b"\0" + struct.pack("!HH", 28 if six else 1, 1)
    way, asked = await asyncio.get_running_loop().create_datagram_endpoint(lambda: _Ask(number), remote_addr=(server, DNS_PORT))
    try:
        way.sendto(query)
        async with asyncio.timeout(timeout):
            data = await asked.answer
    finally:
        way.close()
    if code := data[3] & 15:
        raise NoName(code)

    def skip(at: int) -> int:
        while data[at]:
            if data[at] >= 192:
                return at + 2
            at += data[at] + 1
        return at + 1
    found = []
    try:
        questions, answers = struct.unpack("!HH", data[4:8])
        at = 12
        for _ in range(questions):
            at = skip(at) + 4
        for _ in range(answers):
            at = skip(at)
            kind, _, _, size = struct.unpack("!HHIH", data[at:at + 10])
            at += 10
            if kind in (1, 28) and size in (4, 16) and at + size <= len(data):
                found.append(str(ipaddress.ip_address(data[at:at + size])))
            at += size
    except (IndexError, struct.error):
        pass  # cut short: what was read so far still counts
    return found
