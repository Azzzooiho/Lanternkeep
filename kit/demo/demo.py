#!/usr/bin/env python3
"""A fake project that can be healthy, degraded, down, slow, broken and more. For trying out Lanternkeep.

    python3 kit/demo/demo.py            then open http://127.0.0.1:8099

Add http://127.0.0.1:8099 to Lanternkeep as "A project that describes itself", and switch the demo with its buttons.
Options: --port 8099, --host 127.0.0.1, --token SECRET. Needs only Python 3.9 or newer.
"""
import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

MODES = {
    "healthy": "Everything works",
    "degraded": "One part has a problem",
    "down": "It answers, but nothing works",
    "slow": "Answers after 20 seconds",
    "broken": "Sends half a reply",
    "invalid": "Leaves out what is required",
    "hostile": "Sends page code, endless text and bad links",
    "huge": "Never stops sending",
    "error": "Answers with error 500",
    "frozen": "Repeats a reply from yesterday",
    "stale": "One part stopped running two hours ago",
    "grown": "Gained a check and a number",
    "newer": "Uses a contract version from the future",
    "moved": "Sends visitors somewhere else",
}


def reply(mode: str) -> dict:
    now = datetime.now(timezone.utc)
    made = now - timedelta(days=1) if mode == "frozen" else now
    ran = made - timedelta(hours=2) if mode == "stale" else made
    good = mode not in ("degraded", "down")
    page = {
        "contract": 2 if mode == "newer" else 1, "id": "demo", "name": "Demo project", "version": "1.0.0",
        "description": "A pretend project for trying things out",
        "status": mode if mode in ("degraded", "down") else "ok",
        "summary": {"degraded": "Orders arrive late", "down": "The storage is full"}.get(mode, "All orders are on time"),
        "generated_at": made.isoformat(), "look": {"building": "mill", "colour": "#d9822b"},
        "links": [{"label": "Open the demo", "url": "http://127.0.0.1:8099/"}],
        "checks": [
            {"id": "orders", "label": "Orders", "status": "ok" if good else mode, "checked_at": ran.isoformat(), "valid_for": 3600,
             "message": "The last order arrived on time" if good else "The last order is 3 hours late",
             **({} if good else {"affects": "New orders may be missed", "try": "Press Healthy on the demo's own page"})},
            {"id": "storage", "label": "Storage", "status": "down" if mode == "down" else "ok", "level": "urgent",
             "message": "No space left" if mode == "down" else "Plenty of space"},
        ],
        "metrics": [{"id": "disk", "label": "Storage used", "value": 100 if mode == "down" else 40, "max": 100, "unit": "GB"},
                    {"id": "orders", "label": "Orders today", "value": 84, "unit": "orders"}],
    }
    if mode == "grown":
        page["checks"].append({"id": "mail", "label": "Mail", "status": "ok", "message": "The mailbox answers"})
        page["metrics"].append({"id": "mails", "label": "Mails sent", "value": 12})
    if mode == "invalid":
        del page["name"]
        page["checks"][0]["status"] = "fine"
    if mode == "hostile":
        page["name"] = "<script>alert('name')</script>"
        page["summary"] = "<img src=x onerror=alert(1)> \u202egnp.exe " + "A" * 5000
        page["links"] = [{"label": "Click me", "url": "javascript:alert(1)"}, {"label": "\"><b>x", "url": "http://user:pass@example.com/"}]
        page["checks"][0].update(label="{{ 7*7 }} {n} %s", message="</div></section><h1>Hacked</h1>", affects="{app}", checked_at="9999-99-99")
        page["metrics"][0].update(value=-1e300, max=1, unit="</strong>")
    return page


class Demo(BaseHTTPRequestHandler):
    mode, token = "healthy", ""

    def answer(self, code: int, body: bytes, kind: str = "text/html; charset=utf-8", **headers) -> None:
        self.send_response(code)
        for name, value in {"Content-Type": kind, "Content-Length": str(len(body)), **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/.well-known/homelab-status.json":
            return self.status_page()
        if self.path != "/":
            return self.answer(404, b"Not here")
        buttons = "".join(f'<p><button name="mode" value="{m}"{" disabled" if m == Demo.mode else ""}>{m.capitalize()}</button> {escape(about)}</p>'
                          for m, about in MODES.items())
        self.answer(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Demo project</title><style>body{{font:1.1rem/1.5 system-ui;max-width:40rem;margin:2rem auto;padding:0 1rem;color-scheme:light dark}}
button{{font:inherit;min-width:7rem;padding:.4rem .8rem}}</style><h1>Demo project</h1><p>Now: <strong>{Demo.mode}</strong>.
Lanternkeep notices within a minute or so.</p><form method="post">{buttons}</form></html>""".encode())

    def do_POST(self) -> None:
        length = min(int(self.headers.get("Content-Length") or 0), 1000)
        mode = parse_qs(self.rfile.read(length).decode("utf-8", "replace")).get("mode", [""])[0]
        if mode in MODES:
            Demo.mode = mode
        self.answer(303, b"", Location="/")

    def status_page(self) -> None:
        mode = Demo.mode
        if Demo.token and self.headers.get("Authorization") != f"Bearer {Demo.token}":
            return self.answer(401, b"A token is needed")
        if mode == "error":
            return self.answer(500, b"Something broke")
        if mode == "moved":
            return self.answer(302, b"", Location="/login")
        if mode == "slow":
            time.sleep(20)
        if mode == "huge":
            self.send_response(200)
            self.end_headers()
            while True:
                self.wfile.write(b" " * 65536)
        body = json.dumps(reply(mode)).encode()
        self.answer(200, body[:len(body) // 2] if mode == "broken" else body, "application/json")

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionError, TimeoutError):
            pass  # the other side hung up, as it should when we misbehave

    def log_message(self, *_) -> None:
        pass


if __name__ == "__main__":
    options = argparse.ArgumentParser(description="A fake project for trying out Lanternkeep")
    options.add_argument("--port", type=int, default=8099)
    options.add_argument("--host", default="127.0.0.1")
    options.add_argument("--token", default="")
    options.add_argument("--mode", default="healthy", choices=MODES)
    chosen = options.parse_args()
    Demo.token, Demo.mode = chosen.token, chosen.mode
    print(f"The demo runs at http://{chosen.host}:{chosen.port}  (stop it with Ctrl+C)")
    try:
        ThreadingHTTPServer((chosen.host, chosen.port), Demo).serve_forever()
    except KeyboardInterrupt:
        pass
