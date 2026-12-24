"""The checker: its own thread, which runs what is due and keeps an honest record of when it was not watching."""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

from app import alerts, db, outside, projects, tokens
from app.checks import types
from app.checks.base import Context, Result
from app.engine import history, incidents, reports, status
from app.homelab import machine, power
from app.vault import Vault

log = logging.getLogger("app.checker")
AT_ONCE = 8
GAP = 90            # seconds without a sign of life that count as "not watching"
ALIVE_EVERY = 30
FILES_EVERY = 20
THINK_EVERY = 2     # seconds between looks at what the results mean


def note_time(conn: sqlite3.Connection, now: int, starting: bool = False, booted_at: int = 0) -> None:
    """Notice what happened to time since the last sign of life: not running, asleep, or a corrected clock."""
    last = int(db.setting(conn, "alive_at", "0"))
    if starting and last and last < booted_at <= now:
        power.restarted(conn, last, booted_at, now, clean=db.setting(conn, "stopped") == "1")
    if last and now < last - 5:
        turned_back(conn, now)
    elif last and (now - last > GAP or starting and db.setting(conn, "stopped") == "1" and now > last):
        cause = "stopped" if starting and db.setting(conn, "stopped") == "1" else "cut_off" if starting else "asleep"
        conn.execute("INSERT INTO own_gaps (started_at, ended_at, cause) VALUES (?, ?, ?)", (last, now, cause))
    db.put_setting(conn, "alive_at", now)
    db.put_setting(conn, "stopped", "0")


def turned_back(conn: sqlite3.Connection, now: int) -> None:
    """The clock was ahead and has been corrected. Nothing may claim to come from the future."""
    with db.transaction(conn):
        for table, column in (("check_state", "since"), ("check_state", "last_run"), ("check_state", "last_good"),
                              ("status_changes", "at"), ("push_links", "last_at"), ("reports", "at"), ("project_changes", "at"), ("own_gaps", "started_at"), ("own_gaps", "ended_at"),
                              *incidents.moments(), *power.MOMENTS):
            conn.execute(f"UPDATE {table} SET {column} = ? WHERE {column} > ?", (now, now))
        conn.execute("UPDATE maintenance SET ends_at = ? + ends_at - started_at, started_at = ? WHERE started_at > ?", (now, now, now))
        conn.execute("DELETE FROM points WHERE at > ?", (now,))
        for table in ("points_hour", "points_day"):
            conn.execute(f"DELETE FROM {table} WHERE at > ?", (now,))
        for name, size in (("hours_done", history.HOUR), ("days_done", history.DAY)):
            if int(db.setting(conn, name, "0")) > now:
                db.put_setting(conn, name, now - now % size)
        conn.execute("INSERT INTO own_gaps (started_at, ended_at, cause) VALUES (?, ?, 'clock')", (now, now))


class Checker:
    def __init__(self, open_db: Callable[[], sqlite3.Connection], folder: Path, clock=time.time, mono=time.monotonic,
                 chores: Callable[[], None] | None = None, vault: Vault | None = None):
        self._open, self._folder, self._clock, self._mono = open_db, folder, clock, mono
        self._vault = vault
        self._chores = chores                   # slow work once an hour, such as looking for a new version
        self._due: dict[int, float] = {}        # check id: when, by a clock nobody can change
        self._seen: dict[int, str] = {}         # check id: its settings, to notice changes
        self._running: dict[int, asyncio.Task] = {}
        self._soon: set[int] = set()
        self._files_changed = threading.Event()
        self._stop = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None
        self._thread: threading.Thread | None = None

    # --- from other threads ---

    def start(self) -> None:
        self._thread = threading.Thread(target=self._keep_going, name="checker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._poke()
        if self._thread:
            self._thread.join(timeout=15)

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def look_again(self, check_ids: list[int] = ()) -> None:
        """Something changed in the browser: pick it up now, and run these checks right away."""
        self._soon.update(check_ids)
        self._files_changed.set()
        self._poke()

    def _poke(self) -> None:
        loop, wake = self._loop, self._wake
        if loop and wake:
            try:
                loop.call_soon_threadsafe(wake.set)
            except RuntimeError:
                pass  # it is just stopping

    # --- in its own thread ---

    def _keep_going(self) -> None:
        starting = True
        while not self._stop.is_set():
            try:
                asyncio.run(self._main(starting))
            except Exception:  # whatever happens, watching must go on
                log.exception("The checker hit an unexpected problem and starts again")
                self._stop.wait(5)
            starting = False

    async def _main(self, starting: bool) -> None:
        self._loop, self._wake = asyncio.get_running_loop(), asyncio.Event()
        self._running, self._due, self._seen = {}, {}, {}
        limit = asyncio.Semaphore(AT_ONCE)
        conn = self._open()
        try:
            note_time(conn, int(self._clock()), starting, machine.booted_at())
            alive_at = files_at = tidy_at = self._mono()
            chores_at, busy = self._mono() + 60, None
            projects.sync(conn, self._folder, int(self._clock()))
            history.tidy(conn, int(self._clock()))
            reports.tidy(conn, int(self._clock()))
            incidents.tidy(conn, int(self._clock()))
            alerts.after_start(conn, self._vault, int(self._clock()))
            think_at, outside_at, sending = 0.0, 0.0, {}
            rows = self._load(conn)
            while not self._stop.is_set():
                self._wake.clear()
                tick, now = self._mono(), int(self._clock())
                last_alive = int(db.setting(conn, "alive_at", "0"))
                if tick - alive_at >= ALIVE_EVERY or now - last_alive > GAP or now < last_alive - 5:
                    note_time(conn, now)
                    alive_at = tick
                if self._files_changed.is_set() or tick - files_at >= FILES_EVERY:
                    self._files_changed.clear()
                    projects.sync(conn, self._folder, now)
                    rows, files_at = self._load(conn), tick
                if tick - tidy_at >= history.HOUR:
                    history.tidy(conn, now)
                    reports.tidy(conn, now)
                    incidents.tidy(conn, now)
                    tidy_at = tick
                if self._chores and tick >= chores_at and (busy is None or busy.done()):
                    chores_at = tick + history.HOUR
                    busy = asyncio.create_task(asyncio.to_thread(self._do_chores))
                for check_id, row in rows.items():
                    if check_id not in self._running and (self._due[check_id] <= tick or check_id in self._soon):
                        self._soon.discard(check_id)
                        self._due[check_id] = tick + row["every"]
                        task = asyncio.create_task(self._one(conn, row, limit))
                        self._running[check_id] = task
                        task.add_done_callback(lambda _, i=check_id: self._finished(i))
                if tick >= think_at:
                    think_at = tick + THINK_EVERY
                    self._think(conn, now, sending)
                if self._vault and tick >= outside_at:
                    outside_at = tick + outside.EVERY
                    if not outside.paused(conn, now) and (url := outside.link(conn, self._vault)):
                        sending["outside"] = asyncio.create_task(self._alive_outside(conn, url))
                rest = min([self._due[i] for i in rows if i not in self._running] + [tick + 5]) - self._mono()
                try:
                    await asyncio.wait_for(self._wake.wait(), max(0.2, rest))
                except TimeoutError:
                    pass
            if sending:  # let a message that is on its way arrive, so nobody has to guess whether it did
                await asyncio.wait(sending.values(), timeout=4)
            left = [*self._running.values(), *sending.values()]
            for task in left:
                task.cancel()
            await asyncio.gather(*left, return_exceptions=True)
            db.put_setting(conn, "alive_at", int(self._clock()))
            db.put_setting(conn, "stopped", "1")
        finally:
            conn.close()

    def _finished(self, check_id: int) -> None:
        self._running.pop(check_id, None)
        self._wake.set()  # a second try or a message may be due sooner than the loop thought

    def _think(self, conn: sqlite3.Connection, now: int, sending: dict[str, asyncio.Task]) -> None:
        """What the results mean, and who has to hear it. A fault in here may not stop the watching."""
        try:
            incidents.look(conn, now)
            if self._vault:
                alerts.daily(conn, now)
                for name in alerts.waiting(conn, now):
                    if name not in sending or sending[name].done():
                        sending[name] = asyncio.create_task(self._send(conn, name))
        except Exception:
            log.exception("Working out what is wrong failed")

    async def _send(self, conn: sqlite3.Connection, name: str) -> None:
        try:
            await alerts.send_due(conn, self._vault, name, self._clock)
        except Exception:
            log.exception("Sending alerts through %s failed", name)

    async def _alive_outside(self, conn: sqlite3.Connection, url: str) -> None:
        try:
            outside.note(conn, int(self._clock()), await outside.ping(url))
        except Exception:
            log.exception("The sign of life for the outside watcher failed")

    def _do_chores(self) -> None:
        try:
            self._chores()
        except Exception:
            log.exception("An hourly chore failed")

    def _load(self, conn: sqlite3.Connection) -> dict[int, sqlite3.Row]:
        """The checks to run. New and changed ones are due at once, spread a little so they don't all start together."""
        rows = {r["id"]: r for r in conn.execute(
            "SELECT c.* FROM checks c JOIN projects p ON p.id = c.project_id WHERE p.state = 'active' AND c.gone_at IS NULL AND c.parent_id IS NULL ORDER BY c.id")}
        fresh = 0
        for check_id, row in rows.items():
            settings = f"{row['type']} {row['every']} {row['config']}"
            if self._seen.get(check_id) != settings:
                self._seen[check_id] = settings
                self._due[check_id] = self._mono() + min(0.1 * fresh, row["every"] / 2)
                fresh += 1
        for known in (self._due, self._seen):
            for check_id in [i for i in known if i not in rows]:
                del known[check_id]
        self._soon &= set(rows)
        return rows

    async def _one(self, conn: sqlite3.Connection, row: sqlite3.Row, limit: asyncio.Semaphore) -> None:
        """Run one check. Nothing it does, or fails to do, may reach the others."""
        try:
            check = types()[row["type"]]
            async with limit:
                result = await run_check(conn, row, int(self._clock()), self._vault)
            now = int(self._clock())
            with db.transaction(conn):
                current = conn.execute("SELECT c.config, c.gone_at, p.state FROM checks c JOIN projects p ON p.id = c.project_id "
                                       "WHERE c.id = ?", (row["id"],)).fetchone()
                if not current or current["config"] != row["config"] or current["gone_at"] or current["state"] != "active":
                    return  # it was changed or paused meanwhile, so this answer is about something else
                settled = status.settle(conn, row["id"], result, now, check.confirm)
                history.record(conn, row["id"], now, result.measurements)
                if result.facts:
                    power.learn(conn, result.facts, now)
                if result.report:
                    retry = reports.take(conn, row, result.report, now)
                elif check.reports:  # it asked for a report and got none
                    retry = reports.silence(conn, row, now)
                else:
                    retry = False
                    reports.follow(conn, row, result.message not in ("heartbeat.late", "heartbeat.missed_maybe"), now)
            if (settled.retry or retry) and row["id"] in self._due:
                self._due[row["id"]] = self._mono() + status.RETRY_AFTER
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("The result of check %s could not be stored", row["id"])


async def run_check(conn: sqlite3.Connection, row, now: int, vault: Vault | None = None) -> Result:
    """Run a check within its limits. Always gives a Result."""
    try:
        check, config = types()[row["type"]], json.loads(row["config"])
        target = check.target(config)
        for one in check.targets(config):
            if not projects.is_approved(conn, row["project_id"], one):
                return Result("unknown", "check.not_approved")
        link = conn.execute("SELECT last_at, last_status FROM push_links WHERE check_id = ?", (row["id"],)).fetchone()
        gaps = conn.execute("SELECT started_at, ended_at FROM own_gaps WHERE ended_at >= ?",
                            (link["last_at"],)).fetchall() if link and link["last_at"] else []
        token, lost = tokens.get(conn, vault, row["id"], target) if check.takes_token and vault else ("", False)
        context = Context(now, {"at": link["last_at"], "status": link["last_status"]} if link else None,
                          [tuple(g) for g in gaps], token, lost, lambda key, length: history.past(conn, row["id"], key, now, length))
        async with asyncio.timeout(check.limit):
            return await check.run(config, context)
    except TimeoutError:
        return Result("unknown", "check.cut_off")
    except Exception as exc:
        log.exception("Check %s of type %s failed by itself", row["id"], row["type"])
        return Result("unknown", "check.crashed", {}, type(exc).__name__)
