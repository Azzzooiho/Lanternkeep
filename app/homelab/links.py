"""Suggests which project needs which. Only guesses from what is known; the owner decides."""
from __future__ import annotations

import ipaddress
import json
import socket
import sqlite3

from app import db
from app.checks import types

HOME_NAMES = ("lan", "local", "home", "internal", "arpa", "localhost", "localdomain", "test", "fritz", "box")


def own_address(host: str) -> bool:
    """Whether an address belongs to this machine."""
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    try:  # only an own address can be used to listen on
        with socket.socket(socket.AF_INET6 if ip.version == 6 else socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((host, 0))
        return not ip.is_unspecified and not ip.is_multicast
    except OSError:
        return False


def outside(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and host.rsplit(".", 1)[1] not in HOME_NAMES


def by_type(conn: sqlite3.Connection, name: str) -> list[sqlite3.Row]:
    """Active projects with this type of check."""
    return conn.execute("SELECT DISTINCT p.id, p.slug, p.name FROM projects p JOIN checks c ON c.project_id = p.id "
                        "WHERE p.state = 'active' AND c.type = ? AND c.gone_at IS NULL ORDER BY p.id", (name,)).fetchall()


def suggest(conn: sqlite3.Connection) -> list[dict]:
    """Links that are probably right and don't exist yet: slug and needs, with their names."""
    host, own, net = (next(iter(by_type(conn, n)), None) for n in ("proxmox", "machine", "internet"))
    known: dict[str, set[str]] = {}
    for r in conn.execute("SELECT p.slug, d.needs FROM dependencies d JOIN projects p ON p.id = d.project_id"):
        known.setdefault(r["slug"], set()).add(r["needs"])
    refused = {tuple(x) for x in json.loads(db.setting(conn, "links_refused", "[]"))}

    def reaches(start: str) -> set[str]:
        todo, seen = [start], set()
        while todo:
            for n in known.get(todo.pop(), ()):
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
        return seen
    found = []

    def add(one, other, why: str) -> None:
        if other and one["slug"] != other["slug"] and other["slug"] not in reaches(one["slug"]) and one["slug"] not in reaches(other["slug"]) \
                and (one["slug"], other["slug"]) not in refused and not any(f["slug"] == one["slug"] and f["needs"] == other["slug"] for f in found):
            found.append({"slug": one["slug"], "name": one["name"], "needs": other["slug"], "needs_name": other["name"], "why": why})
    if own:
        add(own, host, "links.vm")
    special = {p["slug"] for p in (host, own, net) if p}
    for p in conn.execute("SELECT id, slug, name FROM projects WHERE state = 'active' ORDER BY name COLLATE NOCASE").fetchall():
        if p["slug"] in special:
            continue
        for c in conn.execute("SELECT type, config FROM checks WHERE project_id = ? AND parent_id IS NULL AND gone_at IS NULL", (p["id"],)):
            kind = types().get(c["type"])
            if not kind or c["type"] == "ups":  # it can be read here, but it doesn't run here
                continue
            hosts = [h for h, _ in kind.targets(json.loads(c["config"]))]
            if c["type"] in ("service", "docker", "backup") or any(own_address(h) for h in hosts):
                add(p, own, "links.here")
            elif c["type"] != "dns" and any(outside(h) for h in hosts):
                add(p, net, "links.outside")
    return found


def refuse(conn: sqlite3.Connection, pairs: list[tuple[str, str]]) -> None:
    before = json.loads(db.setting(conn, "links_refused", "[]"))
    db.put_setting(conn, "links_refused", json.dumps([*before, *[list(p) for p in pairs if list(p) not in before]][-500:]))
