"""Measurements: detailed for two days, then hourly, then daily, so the database stays small."""
from __future__ import annotations

import sqlite3

from app import db

HOUR, DAY = 3600, 86400
KEEP_POINTS, KEEP_HOURS, KEEP_DAYS = 2 * DAY, 90 * DAY, 730 * DAY


def record(conn: sqlite3.Connection, check_id: int, now: int, measurements: dict[str, tuple[float, str]]) -> None:
    for key, (value, unit) in measurements.items():
        conn.execute("INSERT INTO series (check_id, key, unit) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (check_id, key, unit))
        conn.execute("INSERT OR REPLACE INTO points SELECT id, ?, ? FROM series WHERE check_id = ? AND key = ?",
                     (now, value, check_id, key))


def past(conn: sqlite3.Connection, check_id: int, key: str, now: int, length: int) -> list[tuple[int, float]]:
    """Moments and values of one measurement, oldest first. Hourly averages for more than two days."""
    if length <= KEEP_POINTS:
        rows = conn.execute("SELECT p.at, p.value FROM points p JOIN series s ON s.id = p.series_id WHERE s.check_id = ? AND s.key = ? AND p.at > ? ORDER BY p.at",
                            (check_id, key, now - length))
    else:
        rows = conn.execute("SELECT p.at, p.total / p.n FROM points_hour p JOIN series s ON s.id = p.series_id WHERE s.check_id = ? AND s.key = ? AND p.at > ? ORDER BY p.at",
                            (check_id, key, now - length))
    return [tuple(r) for r in rows]


def tidy(conn: sqlite3.Connection, now: int) -> None:
    """Summarise finished hours and days, then drop what is too old. Safe to repeat, and to be cut off."""
    hour, day = now - now % HOUR, now - now % DAY
    with db.transaction(conn):
        # Rebuild only hours whose points are all still there, so a summary is never replaced by half of itself.
        first = max(int(db.setting(conn, "hours_done", "0")), hour - KEEP_POINTS + HOUR)
        conn.execute(
            "INSERT OR REPLACE INTO points_hour SELECT series_id, at - at % 3600, count(*), min(value), max(value), sum(value) "
            "FROM points WHERE at >= ? AND at < ? GROUP BY 1, 2", (first, hour))
        db.put_setting(conn, "hours_done", hour)
        first = max(int(db.setting(conn, "days_done", "0")), day - KEEP_HOURS + DAY)
        conn.execute(
            "INSERT OR REPLACE INTO points_day SELECT series_id, at - at % 86400, sum(n), min(low), max(high), sum(total) "
            "FROM points_hour WHERE at >= ? AND at < ? GROUP BY 1, 2", (first, day))
        db.put_setting(conn, "days_done", day)
    for table, keep in (("points", KEEP_POINTS), ("points_hour", KEEP_HOURS), ("points_day", KEEP_DAYS)):
        conn.execute(f"DELETE FROM {table} WHERE at < ?", (now - keep,))
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    conn.execute("DELETE FROM login_attempts WHERE at < ?", (now - DAY,))
