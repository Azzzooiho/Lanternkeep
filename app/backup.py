"""One file with everything needed to come back: the database, the project files and the project tokens."""
from __future__ import annotations

import os
import re
import sqlite3
import tarfile
import tempfile
import time
from pathlib import Path

from app import db
from app.config import Config

MEMBER = re.compile(r"app\.db|secrets\.json|projects/[a-z0-9][a-z0-9-]{0,39}\.toml")
KEEP_AUTOMATIC = 5


def save(config: Config, label: str = "manual", folder: Path | None = None) -> Path:
    folder = folder or config.backup_dir
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    stem = f"backup-{time.strftime('%Y%m%d-%H%M%S')}-{label}"
    target, count = folder / f"{stem}.tar.gz", 1
    while target.exists():
        count += 1
        target = folder / f"{stem}-{count}.tar.gz"
    handle, partial = tempfile.mkstemp(dir=folder, prefix=".partial-")  # readable only by the app
    os.close(handle)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".work-") as work:
        try:
            copy_path = Path(work) / "app.db"
            origin, copy = db.connect(config.db_path), sqlite3.connect(copy_path)
            try:
                origin.backup(copy)
                copy.execute("PRAGMA journal_mode = DELETE")
            finally:
                copy.close()
                origin.close()
            with tarfile.open(partial, "w:gz", compresslevel=6) as tar:
                tar.add(copy_path, "app.db")
                for path in [config.data_dir / "secrets.json", *sorted(config.project_dir.glob("*.toml"))]:
                    name = path.name if path.parent == config.data_dir else f"projects/{path.name}"
                    if MEMBER.fullmatch(name) and path.is_file():
                        tar.add(path, name)
            os.replace(partial, target)
        except BaseException:
            Path(partial).unlink(missing_ok=True)
            raise
    if label != "manual":  # backups you asked for are never removed
        same = sorted(folder.glob(f"backup-*-{label}*.tar.gz"), key=lambda p: p.stat().st_mtime)
        for old in same[:-KEEP_AUTOMATIC]:
            old.unlink(missing_ok=True)
    return target


def unpack(source: Path, work: Path) -> int:
    """Check a backup and unpack it into an empty folder. Returns its database version, or raises ValueError."""
    if not source.is_file():
        raise ValueError(f"There is no backup at {source}")
    try:
        with tarfile.open(source, "r:gz") as tar:
            for member in tar:
                if not member.isfile() or not MEMBER.fullmatch(member.name):
                    raise ValueError("This file is not a backup made by this app.")
                target = work / member.name
                target.parent.mkdir(exist_ok=True)
                with tar.extractfile(member) as data, target.open("wb") as out:
                    while chunk := data.read(1 << 20):
                        out.write(chunk)
        conn = sqlite3.connect(f"{(work / 'app.db').as_uri()}?mode=ro", uri=True)
        try:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("This backup is damaged.")
            conn.execute("SELECT count(*) FROM users")
            found = conn.execute("PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()
    except (tarfile.TarError, sqlite3.DatabaseError, EOFError, OSError) as exc:
        raise ValueError("This file is not a usable backup.") from exc
    if found > db.latest():
        raise ValueError("This backup comes from a newer version of the app. Update first.")
    return found


def restore(config: Config, source: Path) -> Path | None:
    """Replace everything with a backup. What is there now is saved first. The app must be stopped."""
    config.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=config.data_dir, prefix=".restore-") as folder:
        work = Path(folder)
        unpack(source, work)
        saved = save(config, "before-restore") if config.db_path.exists() else None
        origin, target = sqlite3.connect(work / "app.db"), db.connect(config.db_path)
        try:
            origin.backup(target)
            target.execute("PRAGMA journal_mode = WAL")
            db.migrate(target)
        finally:
            origin.close()
            target.close()
        config.project_dir.mkdir(exist_ok=True, mode=0o700)
        wanted = {p.name: p for p in (work / "projects").glob("*.toml")} if (work / "projects").is_dir() else {}
        for path in config.project_dir.glob("*.toml"):
            if path.name not in wanted:
                path.unlink()
        for name, path in wanted.items():
            path.chmod(0o600)
            os.replace(path, config.project_dir / name)
        secret = config.data_dir / "secrets.json"
        if (work / "secrets.json").exists():
            (work / "secrets.json").chmod(0o600)
            os.replace(work / "secrets.json", secret)
        else:
            secret.unlink(missing_ok=True)
    return saved
