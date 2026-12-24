"""What is worth knowing about a machine, wherever it comes from, and an honest guess at when a disk is full."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from app.checks.base import Context, Result
from app.contract import Item, Metric, Report
from app.engine.status import worst
from app.web import text

GB, DAY = 1e9, 86400
REAL = ("ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "bcachefs")
SKIP = re.compile(r"/(boot|run|snap|proc|sys|dev)(/|$)|/var/lib/(docker|containers|kubelet)/")
LOOK_BACK, ENOUGH, FAR, SOON = 30 * DAY, 14 * DAY, 90, 14     # seconds of history, and days ahead


@dataclass(frozen=True)
class Disk:
    name: str
    used: float        # bytes
    size: float


@dataclass
class Machine:
    cpu: float | None = None          # percent
    cores: int = 0
    memory: tuple[float, float] | None = None        # used and total, in bytes
    disks: list[Disk] = field(default_factory=list)
    temperature: float | None = None
    booted: int = 0
    failed: list[str] | None = None   # services that failed, or None if that isn't known
    version: str = ""


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "root"


def booted_at() -> int:
    """When this machine started, or 0."""
    try:
        with open("/proc/stat", encoding="ascii") as file:
            return next(int(x.split()[1]) for x in file if x.startswith("btime "))
    except (OSError, StopIteration, ValueError):
        return 0


def _slope(points: list[tuple[int, float]]) -> tuple[float, float]:
    """The straight line through these points: growth per second, and how well it fits (0 to 1)."""
    n = len(points)
    mx, my = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    xx, yy, xy = (sum(f) for f in zip(*(((x - mx) ** 2, (y - my) ** 2, (x - mx) * (y - my)) for x, y in points)))
    return (xy / xx, xy * xy / (xx * yy)) if xx and yy else (0.0, 0.0)


def days_left(points: list[tuple[int, float]], size: float) -> int | None:
    """In how many days a disk is full at this pace. None unless there is enough steady growth to say so honestly."""
    if len(points) < 100 or points[-1][0] - points[0][0] < ENOUGH:
        return None
    pace, fit = _slope(points)
    # It has to grow steadily, and lately about as fast as over the whole time. One big copy isn't a trend.
    lately = [_slope(points[-(len(points) // part):])[0] for part in (2, 3)]
    if pace <= 0 or fit < 0.7 or not all(pace / 2 <= x <= pace * 2 for x in lately):
        return None
    left = (size - points[-1][1]) / max(pace, *lately) / DAY
    return max(0, int(left)) if left <= FAR else None


def gigabytes(value: float) -> str:
    return text.amount(round(value / GB, 1))


def disk_item(id_: str, label: str, used: float, size: float, context: Context, warn: int = 85, full: int = 95) -> Item:
    share, args = used / size * 100 if size else 0, {"used": gigabytes(used), "size": gigabytes(size)}
    left = days_left(context.past(f"m:{id_}", LOOK_BACK), size / GB)
    if share >= full:
        return Item(id_, label, "down", key="machine.disk_full", args=args, level="urgent")
    if left is not None and left <= SOON:
        return Item(id_, label, "degraded", key="machine.disk_soon", args={**args, "n": left})
    if share >= warn:
        return Item(id_, label, "degraded", key="machine.disk_high", args=args)
    return Item(id_, label, "ok", key="machine.disk_grows" if left is not None else "machine.disk_ok", args={**args, **({"n": left} if left is not None else {})})


def share_item(id_: str, used: float, size: float, high: int) -> Item:
    much = size and used / size * 100 >= high
    return Item(id_, text.t(f"machine.{id_}"), "degraded" if much else "ok", key=f"machine.{id_}_{'high' if much else 'ok'}", args={"used": gigabytes(used), "size": gigabytes(size)})


def metric(id_: str, value: float, unit: str, high: float | None = None, label: str = "") -> Metric:
    return Metric(id_, label or text.t(f"machine.{id_}"), value, unit, high)


def judge(m: Machine, context: Context, config: dict, name: str = "") -> Result:
    items, numbers = [], []
    if m.cpu is not None:
        numbers.append(metric("cpu", round(m.cpu, 1), "%", 100))
        past = [v for _, v in context.past("m:cpu", 1200)] + [m.cpu]
        busy = len(past) >= 4 and min(past[-4:]) >= 95
        items.append(Item("cpu", text.t("machine.cpu"), "degraded" if busy else "ok", key="machine.cpu_high" if busy else "machine.cpu_ok", args={"share": round(m.cpu)}))
    if m.memory:
        numbers.append(metric("memory", round(m.memory[0] / GB, 2), "GB", round(m.memory[1] / GB, 2)))
        items.append(share_item("memory", *m.memory, 95))
    for d in m.disks[:20]:
        id_, label = f"disk-{slug(d.name)}", text.t("machine.disk", name=d.name)
        numbers.append(metric(id_, round(d.used / GB, 2), "GB", round(d.size / GB, 2), label))
        items.append(disk_item(id_, label, d.used, d.size, context, config["disk_warn"], config["disk_full"]))
    if m.temperature is not None:
        numbers.append(metric("temperature", round(m.temperature, 1), "°C"))
        hot = m.temperature >= config["hot"]
        items.append(Item("temperature", text.t("machine.temperature"), "degraded" if hot else "ok", key="machine.temperature_high" if hot else "machine.temperature_ok", args={"degrees": round(m.temperature)}))
    if m.failed is not None:
        items.append(Item("services", text.t("machine.services"), "degraded" if m.failed else "ok", key="machine.services_failed" if m.failed else "machine.services_ok",
                          args={"names": ", ".join(m.failed[:5])}))
    state = worst([i.status for i in items]) if items else "unknown"
    report = Report("", name, state, version=m.version, checks=tuple(items), metrics=tuple(numbers))
    return Result("ok", "machine.up", {"at": m.booted}, report=report) if m.booted else Result("ok", "machine.answers", {}, report=report)


# --- this machine, straight from Linux --------------------------------------------------------------


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as file:
        return file.read(1_000_000)


def cpu_times() -> tuple[float, float]:
    """Time spent busy and in total, since the start."""
    values = [float(x) for x in _read("/proc/stat").splitlines()[0].split()[1:9]]
    return sum(values) - values[3] - values[4], sum(values)


def busy_share(before: tuple[float, float], after: tuple[float, float]) -> float | None:
    total = after[1] - before[1]
    return max(0.0, min(100.0, (after[0] - before[0]) / total * 100)) if total > 0 else None


def own_disks() -> list[Disk]:
    found: dict[str, tuple[str, str]] = {}
    for line in _read("/proc/self/mounts").splitlines():
        device, folder, kind = line.split()[:3]
        folder = folder.replace("\\040", " ")
        if kind in REAL and not SKIP.match(folder) and (device not in found or len(folder) < len(found[device][0])):
            found[device] = (folder, kind)
    disks = []
    for folder, _ in sorted(found.values()):
        try:
            s = os.statvfs(folder)
        except OSError:
            continue
        # The way "df" counts: space that only root may use is not free.
        used, free = (s.f_blocks - s.f_bfree) * s.f_frsize, s.f_bavail * s.f_frsize
        if used + free > 100e6:
            disks.append(Disk(folder, used, used + free))
    return disks


def own_temperature() -> float | None:
    found = []
    for base, names in (("/sys/class/hwmon", re.compile(r"temp\d+_input$")), ("/sys/class/thermal", re.compile(r"temp$"))):
        for one in (os.listdir(base) if os.path.isdir(base) else ()):
            try:
                found += [int(_read(f"{base}/{one}/{n}")) / 1000 for n in os.listdir(f"{base}/{one}") if names.match(n)]
            except (OSError, ValueError):
                continue
        if found:
            break
    real = [t for t in found if 1 < t < 150]
    return max(real) if real else None


def own() -> Machine:
    memory = {x.split(":")[0]: int(x.split()[1]) * 1024 for x in _read("/proc/meminfo").splitlines() if x.endswith("kB")}
    return Machine(None, os.cpu_count() or 1, (memory["MemTotal"] - memory["MemAvailable"], memory["MemTotal"]), own_disks(), own_temperature(), booted_at())


# --- node_exporter ----------------------------------------------------------------------------------

LINE = re.compile(r"(node_\w+)(?:\{(.*)\})? (\S+)(?: \d+)?$")
LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def from_exporter(page: str) -> tuple[Machine, tuple[float, float]]:
    """A machine from the page of node_exporter, and its processor times."""
    one: dict[str, float] = {}
    size: dict[str, tuple[str, str, float]] = {}
    room, free, heat, failed, busy, total, cores, units, version = {}, {}, [], [], 0.0, 0.0, set(), False, ""
    for raw in page.splitlines():
        found = LINE.match(raw)
        if not found:
            continue
        name, given = found[1], dict(LABEL.findall(found[2] or ""))
        try:
            value = float(found[3])
        except ValueError:
            continue
        if name == "node_cpu_seconds_total":
            cores.add(given.get("cpu"))
            if given.get("mode") not in ("guest", "guest_nice"):
                total += value
                busy += 0 if given.get("mode") in ("idle", "iowait") else value
        elif name in ("node_memory_MemTotal_bytes", "node_memory_MemAvailable_bytes", "node_boot_time_seconds"):
            one[name] = value
        elif name == "node_filesystem_size_bytes" and given.get("fstype") in REAL and not SKIP.match(given.get("mountpoint", "")):
            folder, device = given["mountpoint"], given.get("device", "")
            if device not in size or len(folder) < len(size[device][0]):
                size[device] = (folder, device, value)
        elif name == "node_filesystem_avail_bytes":
            room[given.get("mountpoint")] = value
        elif name == "node_filesystem_free_bytes":
            free[given.get("mountpoint")] = value
        elif name == "node_hwmon_temp_celsius" and 1 < value < 150:
            heat.append(value)
        elif name == "node_systemd_unit_state":
            units = True
            if given.get("state") == "failed" and value:
                failed.append(given.get("name", ""))
        elif name == "node_uname_info":
            version = given.get("release", "")[:40]
    disks = []
    for folder, _, all_ in sorted(size.values()):
        if folder in room and folder in free and all_ > 100e6:
            used = all_ - free[folder]
            disks.append(Disk(folder, used, used + room[folder]))
    memory = (one["node_memory_MemTotal_bytes"] - one["node_memory_MemAvailable_bytes"], one["node_memory_MemTotal_bytes"]) if len({*one} & {"node_memory_MemTotal_bytes", "node_memory_MemAvailable_bytes"}) == 2 else None
    return Machine(None, len(cores), memory, disks, max(heat) if heat else None, int(one.get("node_boot_time_seconds", 0)), failed if units else None, version), (busy, total)


