"""Proxmox: the host, its virtual machines, storage, disks and backups. Uses a token that can only look, and refuses any other."""
from __future__ import annotations

import asyncio
import json
import re
import ssl
from dataclasses import replace

from app.checks import net
from app.checks.base import BadSetting, CheckType, Context, Result, Setting, address, seconds
from app.checks.machine import LIMITS
from app.contract import Item, Report
from app.homelab import machine
from app.web import text

MOST = 4_000_000
TOKEN = re.compile(r"[^\s@!=]+@[^\s@!=]+![A-Za-z][\w.-]+=[0-9a-fA-F-]{36}")
HOUR = 3600
MOST_GUESTS = 100


class Refused(Exception):
    """Proxmox answered, but not with what was asked. `result` says why."""

    def __init__(self, result: Result):
        super().__init__(result.message)
        self.result = result


def rights(found: dict) -> tuple[bool, list[str]]:
    """Whether a token can look at the host, and everything it could change."""
    all_ = {name for given in found.values() if isinstance(given, dict) for name in given}
    return {"Sys.Audit", "VM.Audit", "Datastore.Audit"} <= all_, sorted(n for n in all_ if not n.endswith(".Audit"))


class Host:
    """One Proxmox address with its token. Remembers what rarely changes."""

    def __init__(self, url: str, token: str, mark: str):
        self.url, self.token, self.mark = url.rstrip("/"), token, mark
        self.trust: ssl.SSLContext | None = None
        self.kept: dict[str, tuple[int, object]] = {}

    async def open(self) -> None:
        """Make sure it is the server that was confirmed, before the token goes anywhere."""
        if self.mark and not self.trust:
            raw = await net.certificate(*address(self.url), 6)
            if net.fingerprint(raw) != self.mark:
                raise Refused(Result("unknown", "proxmox.other_certificate", {}, net.fingerprint(raw)))
            self.trust = net.only(raw)

    async def get(self, path: str):
        await self.open()
        try:
            reply = await net.fetch(f"{self.url}/api2/json{path}", 8, MOST, {"Authorization": f"PVEAPIToken={self.token}", "Accept": "application/json"}, trust=self.trust)
        except net.TROUBLE:
            self.trust = None  # look at the certificate again next time: it may have been renewed
            raise
        if reply.code != 200:
            key = "proxmox.token" if reply.code == 401 else "proxmox.no_rights" if reply.code == 403 else "proxmox.odd"
            raise Refused(Result("unknown", key, {}, f"HTTP {reply.code} for {path.split('?')[0]}"))
        try:
            return json.loads(reply.body)["data"]
        except (ValueError, KeyError, TypeError):
            raise Refused(Result("unknown", "proxmox.odd", {}, f"unreadable reply for {path.split('?')[0]}")) from None

    async def rarely(self, path: str, now: int, age: int):
        """The same, but asked again only after a while."""
        at, value = self.kept.get(path, (0, None))
        if not at or not 0 <= now - at < age:
            value = await self.get(path)
            self.kept[path] = (now, value)
        return value

    async def only_looks(self, now: int) -> None:
        able, change = rights(await self.rarely("/access/permissions", now, HOUR))
        if change:
            self.kept.pop("/access/permissions", None)  # ask again right after it was repaired
            raise Refused(Result("unknown", "proxmox.too_much", {}, ", ".join(change[:12])))
        if not able:
            self.kept.pop("/access/permissions", None)
            raise Refused(Result("unknown", "proxmox.no_rights"))


def stopped_tidily(tasks: list[dict], booted: int) -> bool | None:
    """Whether the host was shut down properly before it started at `booted`. Proxmox then stops all machines in one task."""
    before = [t for t in tasks if isinstance(t.get("starttime"), int) and t["starttime"] < booted - 5]
    stop = max((t["starttime"] for t in before if t.get("type") == "stopall"), default=0)
    start = max((t["starttime"] for t in before if t.get("type") == "startall"), default=0)
    return None if not stop and not start else stop > start


def _guest(one: dict, starts: bool | None, now: int) -> Item:
    label = f"{one.get('name') or one['vmid']} ({one['vmid']})"[:80]
    id_, up = f"vm-{one['vmid']}", one.get("status") == "running"
    if up:
        return Item(id_, label, "ok", key="proxmox.vm_up", args={"at": now - int(one.get("uptime") or 0)})
    if one.get("status") not in ("stopped", "paused", "suspended"):
        return Item(id_, label, "unknown", key="proxmox.vm_unknown")
    if starts is None:
        return Item(id_, label, "unknown", key="proxmox.vm_off_unsure")
    return Item(id_, label, "down" if starts else "ok", key="proxmox.vm_down" if starts else "proxmox.vm_off")


class Proxmox(CheckType):
    name = "proxmox"
    settings = (Setting("url", "url", required=True), Setting("backups", "duration", "", low=HOUR, high=365 * 86400), Setting("fingerprint", advanced=True), *LIMITS)
    takes_token = True
    reports = True
    guided = True
    section = "machine"
    limit = 45

    def __init__(self):
        self._hosts: dict[tuple, Host] = {}

    def clean(self, given: dict) -> dict:
        config = super().clean(given)
        if not config["url"].startswith("https://"):
            raise BadSetting("url", "setting.https")  # the token would travel unprotected
        config["fingerprint"] = config["fingerprint"].upper()
        if config["fingerprint"] and not re.fullmatch(r"([0-9A-F]{2}:){31}[0-9A-F]{2}", config["fingerprint"]):
            raise BadSetting("fingerprint", "setting.fingerprint")
        return config

    def target(self, config: dict) -> tuple[str, int]:
        return address(config["url"])

    async def run(self, config: dict, context: Context) -> Result:
        if context.token_lost:
            return Result("unknown", "contract.token_lost")
        if not context.token:
            return Result("unknown", "proxmox.no_token")
        if not TOKEN.fullmatch(context.token):
            return Result("unknown", "proxmox.token_shape")
        key = (config["url"], context.token, config["fingerprint"])
        host = self._hosts.get(key)
        if not host:
            if len(self._hosts) > 20:
                self._hosts.clear()
            host = self._hosts[key] = Host(*key)
        try:
            return await self._look(host, config, context)
        except Refused as exc:
            return exc.result
        except ssl.SSLError as exc:
            return Result("unknown", "proxmox.other_certificate", {}, type(exc).__name__)
        except net.TROUBLE as exc:
            return net.failed(exc, self.target(config)[0], 8)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            return Result("unknown", "proxmox.odd", {}, type(exc).__name__)

    async def _look(self, host: Host, config: dict, context: Context) -> Result:
        now = context.now
        await host.only_looks(now)
        version, everything = await asyncio.gather(host.rarely("/version", now, HOUR), host.get("/cluster/resources"))
        nodes = sorted((x for x in everything if x["type"] == "node"), key=lambda x: x["node"])
        guests = sorted((x for x in everything if x["type"] in ("qemu", "lxc") and not x.get("template")), key=lambda x: int(x["vmid"]))[:MOST_GUESTS]
        items: list[Item] = []
        numbers: list = []
        facts: dict = {}
        several, booted, roots = len(nodes) > 1, 0, set()
        for node in nodes[:10]:
            name = node["node"]
            if node.get("status") != "online":
                items.append(Item(f"host-{machine.slug(name)}", text.t("proxmox.host", name=name), "down", key="proxmox.host_down"))
                continue
            state = await host.get(f"/nodes/{name}/status")
            booted = now - int(state.get("uptime") or 0)
            disk = state.get("rootfs") or {}
            roots.add((name, disk.get("total")))
            found = machine.Machine(float(state.get("cpu") or 0) * 100, 0, (state["memory"]["used"], state["memory"]["total"]),
                                    [machine.Disk("/", disk["total"] - disk["avail"], disk["total"])] if disk.get("total") else [])
            one = machine.judge(found, context if not several else _elsewhere(context, name), config).report
            before, words = (f"{machine.slug(name)}-", f"{name}: ") if several else ("", "")
            items += [_renamed(i, before, words) for i in one.checks]
            numbers += [_renamed(m, before, words) for m in one.metrics]
            items += await self._disks(host, name, before, words, now)
            if not several:
                facts = {"host_booted_at": booted}
                tasks = await host.rarely(f"/nodes/{name}/tasks?typefilter=stopall&source=all&limit=10", now, 600) + \
                    await host.rarely(f"/nodes/{name}/tasks?typefilter=startall&source=all&limit=10", now, 600)
                if (clean := stopped_tidily(tasks, booted)) is not None:
                    facts["host_clean"] = clean
        for one in guests:
            items.append(_guest(one, await self._starts(host, one, now), now))
            if one.get("status") == "running":
                size = float(one.get("maxmem") or 0)
                numbers.append(machine.metric(f"vm-{one['vmid']}.cpu", round(float(one.get("cpu") or 0) * 100, 1), "%", 100, text.t("proxmox.vm_cpu", name=one.get("name") or one["vmid"])))
                numbers.append(machine.metric(f"vm-{one['vmid']}.memory", round(min(float(one.get("mem") or 0), size) / 1e9, 2), "GB", round(size / 1e9, 2) or None,
                                              text.t("proxmox.vm_memory", name=one.get("name") or one["vmid"])))
        items += self._storage(everything, roots, several, config, context, numbers)
        if config["backups"]:
            items.append(await self._backups(host, nodes, seconds(config["backups"]), now))
        report = Report("", "", "ok", version=str(version.get("version", ""))[:40], checks=tuple(items), metrics=tuple(numbers))
        old = str(version.get("version", "")).split(".")[0] in ("5", "6", "7", "8")
        return Result("ok", "proxmox.old" if old else "proxmox.up", {"at": booted, "version": report.version}, report=report, facts=facts) if booted and not several \
            else Result("ok", "proxmox.answers", {"version": report.version}, report=report)

    async def _starts(self, host: Host, one: dict, now: int) -> bool | None:
        """Whether a machine is meant to run: Proxmox starts it by itself."""
        if one.get("status") == "running":
            return None
        try:
            return bool(int((await host.rarely(f"/nodes/{one['node']}/{one['type']}/{one['vmid']}/config", now, 600)).get("onboot") or 0))
        except Refused:
            return None

    async def _disks(self, host: Host, node: str, before: str, words: str, now: int) -> list[Item]:
        items = []
        try:
            found = await host.rarely(f"/nodes/{node}/disks/list", now, HOUR)
        except Refused:
            return [Item(f"{before}health", words + text.t("proxmox.health"), "unknown", key="proxmox.disk_unknown")]
        for one in found[:20]:
            health, left = str(one.get("health") or "UNKNOWN").upper(), one.get("wearout")
            left = int(left) if str(left).isdigit() else None
            name = str(one.get("model") or one.get("devpath") or "").strip()[:40]
            item = {"id": f"{before}health-{machine.slug(str(one.get('devpath', '')).removeprefix('/dev/'))}", "label": words + text.t("proxmox.disk", name=name)}
            if health in ("PASSED", "OK"):
                worn = left is not None and left <= 10
                items.append(Item(**item, status="degraded" if worn else "ok", key="proxmox.disk_worn" if worn else "proxmox.disk_ok", args={"n": left} if worn else {}))
            elif health != "UNKNOWN":
                items.append(Item(**item, status="down", key="proxmox.disk_bad", level="urgent"))
            # A disk that never tells how it is, such as a virtual one or a USB stick, isn't a problem to show forever.
        return items

    def _storage(self, everything: list[dict], roots: set, several: bool, config: dict, context: Context, numbers: list) -> list[Item]:
        items, seen = [], set()
        for one in sorted((x for x in everything if x["type"] == "storage"), key=lambda x: (x["storage"], x["node"])):
            size, name = float(one.get("maxdisk") or 0), one["storage"]
            if one.get("shared") and name in seen or (one["node"], one.get("maxdisk")) in roots:
                continue  # the same storage again, or a folder on the disk that is already shown
            seen.add(name)
            label = text.t("proxmox.storage", name=f"{name}, {one['node']}" if several and not one.get("shared") else name)
            id_ = f"storage-{machine.slug(name)}" + (f"-{machine.slug(one['node'])}" if several and not one.get("shared") else "")
            if one.get("status") != "available":
                items.append(Item(id_, label, "down" if one.get("status") == "unavailable" else "unknown", key="proxmox.storage_gone"))
            elif size:
                numbers.append(machine.metric(id_, round(float(one.get("disk") or 0) / 1e9, 2), "GB", round(size / 1e9, 2), label))
                items.append(machine.disk_item(id_, label, float(one.get("disk") or 0), size, context, config["disk_warn"], config["disk_full"]))
        return items[:30]

    async def _backups(self, host: Host, nodes: list[dict], age: int, now: int) -> Item:
        """How the backup jobs went. Listing the backup files would need a right that also allows making them."""
        label, tasks = text.t("proxmox.backups"), []
        for node in nodes[:10]:
            if node.get("status") == "online":
                tasks += await host.rarely(f"/nodes/{node['node']}/tasks?typefilter=vzdump&source=all&limit=100", now, 600)
        done = sorted((t for t in tasks if t.get("endtime") and t.get("status")), key=lambda t: t["endtime"], reverse=True)
        fine = [t for t in done if t["status"] == "OK" or str(t["status"]).startswith("WARNINGS")]
        if done and done[0] not in fine:
            return Item("backups", label, "down", key="proxmox.backup_failed", args={"at": done[0]["endtime"]}, level="minor")
        if not fine:
            return Item("backups", label, "unknown", key="proxmox.backup_none")
        late = now - fine[0]["endtime"] > age
        return Item("backups", label, "down" if late else "ok", key="proxmox.backup_old" if late else "proxmox.backup_ok", args={"at": fine[0]["endtime"]}, level="minor")


def _elsewhere(context: Context, node: str) -> Context:
    return replace(context, past=lambda key, length: context.past(f"m:{machine.slug(node)}-{key.removeprefix('m:')}", length))


def _renamed(one, before: str, words: str):
    return replace(one, id=before + one.id, label=words + one.label)


CHECK = Proxmox()
