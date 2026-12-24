"""Command line: serve, migrate, backup, restore, stats, set-password, setup-code, test-contract."""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from app import activity, backup, db
from app.config import PRODUCT_NAME, VERSION, load_config


def main() -> int:
    parser = argparse.ArgumentParser(prog="app", description=f"{PRODUCT_NAME} {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the web pages and the checker")
    commands.add_parser("migrate", help="bring the database up to date")
    save = commands.add_parser("backup", help="save everything in one file")
    save.add_argument("folder", nargs="?", type=Path)
    save.add_argument("--label", default="manual", choices=["manual", "before-update"])
    commands.add_parser("restore", help="go back to a backup (stop the app first)").add_argument("file", type=Path)
    commands.add_parser("stats", help="show memory and disk use")
    commands.add_parser("set-password", help="choose a new password if you forgot yours")
    commands.add_parser("setup-code", help="show the code for creating the first account")
    test = commands.add_parser("test-contract", help="say what is wrong with a project's status page")
    test.add_argument("where", help="an address, a file, or - for text that is piped in")
    test.add_argument("--ask-token", action="store_true", help="ask for the token of the project")
    test.add_argument("--any-certificate", action="store_true", help="accept an https certificate you made yourself")
    args = parser.parse_args()
    if args.command == "test-contract":
        return test_contract(args)
    config = load_config()

    if args.command == "serve":
        import uvicorn

        from app.web.app import create_app

        uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="warning",
                    access_log=False, limit_concurrency=60, server_header=False, timeout_graceful_shutdown=5)
        return 0
    if args.command == "restore":
        try:
            saved = backup.restore(config, args.file)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        print("Everything is back to how it was in that backup.")
        if saved:
            print(f"What you had just now was saved first, in {saved}.")
        if lost_secrets(config):
            print("This backup comes from another machine, so its encrypted secrets can't be read here. "
                  "Two-step login was turned off. Turn it on again under Settings.")
        return 0
    if args.command == "stats":
        return stats(config)
    if not config.db_path.exists() and args.command != "migrate":
        print(f"There is no database yet at {config.db_path}.", file=sys.stderr)
        return 1
    if args.command == "backup":
        print(backup.save(config, args.label, args.folder))
        return 0
    config.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    conn = db.connect(config.db_path)
    try:
        if args.command == "migrate":
            print(f"Applied {db.migrate(conn, lambda: backup.save(config, 'before-update'))} database change(s).")
            return 0
        return setup_code(config, conn) if args.command == "setup-code" else new_password(conn)
    finally:
        conn.close()


def test_contract(args) -> int:
    """The tester of the web page, for a terminal. Ends with 0 only if the status page can be used."""
    import asyncio
    import time

    from app import contract, tokens
    from app.checks import contract as status_page
    from app.checks.base import BadSetting, Setting
    from app.web import text

    now = int(time.time())
    if "://" in args.where:
        try:
            url = Setting("url", "url").clean(args.where)
        except BadSetting as exc:
            print(text.t(exc.key, **exc.args_), file=sys.stderr)
            return 2
        # Asked for, never an option: other users of the machine can see the options of a command.
        token = tokens.clean(getpass.getpass("Token: ")) if args.ask_token else ""
        if token is None:
            print(text.t("setting.token"), file=sys.stderr)
            return 2
        print(text.t("tester.looked_at", address=status_page.page_of(url)))
        result, problems = asyncio.run(status_page.look(url, token, now, any_certificate=args.any_certificate))
    else:
        try:
            with (sys.stdin.buffer if args.where == "-" else open(args.where, "rb")) as file:
                raw = file.read(contract.MOST_BYTES + 1)
        except OSError as exc:
            print(exc, file=sys.stderr)
            return 2
        result, problems = status_page.judge(raw, now)
    report = result.report
    print(text.t("tester.good" if report and not problems else "tester.almost" if report else "tester.bad") + ".")
    if not report:
        print(text.say(result.message, result.args))
        if text.has(f"{result.message}.try"):
            print(text.say(f"{result.message}.try", result.args))
    for problem in problems:
        print("- " + text.t(f"contract.bad.{problem.key}", **problem.as_args()))
    if report:
        print(f"{report.name}: {text.t(f'status.{result.status}')}. {text.say(result.message, result.args)}")
        print(f"{text.t('report.checks', n=len(report.checks))}, {text.t('report.metrics', n=len(report.metrics))}.")
    return 0 if report else 1


def lost_secrets(config) -> bool:
    """After a restore on a new machine nobody could log in with a two-step secret that can't be read."""
    from app.vault import Unreadable, Vault
    from app.web import auth

    conn, lost = db.connect(config.db_path), False
    try:
        for user in conn.execute("SELECT id, totp_sealed FROM users WHERE totp_sealed <> ''").fetchall():
            try:
                Vault(config.key_path).open(user["totp_sealed"], f"totp:{user['id']}")
            except Unreadable:
                auth.turn_off_two_step(conn, user["id"])
                lost = True
    finally:
        conn.close()
    return lost


def setup_code(config, conn) -> int:
    from app.web import auth

    if not conn.execute("SELECT 1 FROM users").fetchone():
        print(auth.setup_code(config.setup_code_path))
    return 0


def new_password(conn) -> int:
    from app.web import auth

    user = conn.execute("SELECT id, name FROM users ORDER BY id LIMIT 1").fetchone()
    if not user:
        print("There is no account yet. Open the app in a browser to create one.", file=sys.stderr)
        return 1
    password = getpass.getpass(f"New password for {user['name']}: ")
    if len(password) < auth.MIN_PASSWORD or password != getpass.getpass("Again: "):
        print(f"Passwords must match and have at least {auth.MIN_PASSWORD} characters.", file=sys.stderr)
        return 1
    auth.set_password(conn, user["id"], password)
    print("Done. Every device has been signed out.")
    if conn.execute("SELECT totp_sealed FROM users WHERE id = ?", (user["id"],)).fetchone()[0]:
        auth.turn_off_two_step(conn, user["id"])
        print("Two-step login was turned off, in case you lost your phone too. Turn it on again under Settings.")
    activity.note(conn, "", "password_command")
    return 0


def size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else 0


def stats(config) -> int:
    print(f"Database: {sum(size(Path(f'{config.db_path}{end}')) for end in ('', '-wal', '-shm')) / 1e6:.1f} MB")
    print(f"Backups:  {size(config.backup_dir) / 1e6:.1f} MB")
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            command = (status.parent / "cmdline").read_bytes().split(b"\0")
            # "-m app serve" could be another program too, so also look at where it keeps its data.
            if command[-4:-1] == [b"-m", b"app", b"serve"] and status.parent.owner() == config.data_dir.owner():
                lines = dict(l.split(":", 1) for l in status.read_text().splitlines() if ":" in l)
                print(f"Memory:   {int(lines['VmRSS'].split()[0]) / 1024:.0f} MB now, "
                      f"{int(lines['VmHWM'].split()[0]) / 1024:.0f} MB at most (process {status.parent.name})")
        except (OSError, KeyError):
            continue
    return 0


if __name__ == "__main__":
    sys.exit(main())
