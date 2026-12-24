"""When the internet was gone, worked out from what the internet check recorded."""
from __future__ import annotations

import sqlite3
import time


def drops(conn: sqlite3.Connection, check_id: int, now: int, since: int = 0) -> list[dict]:
    """Every time the connection was down, newest first. `sure` is false when nobody saw it end."""
    found, start = [], None
    for r in conn.execute("SELECT at, status FROM status_changes WHERE check_id = ? AND at >= ? ORDER BY at, id", (check_id, since)):
        if r["status"] == "down":
            start = r["at"] if start is None else start
        elif start is not None:
            found.append({"started_at": start, "ended_at": r["at"], "length": r["at"] - start, "sure": r["status"] in ("ok", "degraded")})
            start = None
    if start is not None:
        found.append({"started_at": start, "ended_at": None, "length": now - start, "sure": True})
    return found[::-1]


def months(found: list[dict], most: int = 12) -> list[dict]:
    sums: dict[tuple[int, int], dict] = {}
    for d in found:
        when = time.localtime(d["started_at"])
        one = sums.setdefault((when.tm_year, when.tm_mon), {"year": when.tm_year, "month": when.tm_mon, "n": 0, "length": 0})
        one["n"], one["length"] = one["n"] + 1, one["length"] + d["length"]
    return list(sums.values())[:most]
