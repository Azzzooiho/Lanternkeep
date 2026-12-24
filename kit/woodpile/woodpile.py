#!/usr/bin/env python3
"""Woodpile watches how full the disks are. Usage: python3 woodpile.py FOLDER..."""
import hmac
import json
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EVERY = 60
piles = {}  # folder: (when it was measured, bytes used, bytes in total), or (when, None, None) if that failed


def measure(folders):
    for folder in folders:
        try:
            use = shutil.disk_usage(folder)
            piles[folder] = (time.time(), use.total - use.free, use.total)
        except OSError:
            piles[folder] = (time.time(), None, None)


def check(number, pile):
    base = {"id": f"disk-{number}", "label": f"Disk {number}", "valid_for": 2 * EVERY}
    if pile is None:
        return {**base, "status": "unknown", "message": "Not measured yet"}
    when, used, total = pile
    base["checked_at"] = datetime.fromtimestamp(when, timezone.utc).isoformat()
    if used is None:
        return {**base, "status": "unknown", "message": "The disk can't be read", "try": "Check that the disk is connected"}
    full = 100 * used / total
    if full < 85:
        return {**base, "status": "ok", "message": f"{full:.0f}% full"}
    return {**base, "status": "degraded" if full < 95 else "down", "message": f"{full:.0f}% full", "level": "urgent" if full >= 95 else "minor",
            "affects": "Programs that save to this disk will stop working when it's full", "try": "Delete or move large files you no longer need"}


def status(folders):
    checks = [check(n, piles.get(f)) for n, f in enumerate(folders, 1)]
    found = [c["status"] for c in checks]
    worst = next((s for s in ("down", "degraded", "unknown") if s in found), "ok")
    return {
        "contract": 1, "id": "woodpile", "name": "Woodpile", "description": "Watches how full the disks are", "version": "1.0.0",
        "status": worst, "summary": {"ok": "There is enough room", "unknown": "Not every disk could be measured"}.get(worst, "A disk is getting full"),
        "generated_at": datetime.now(timezone.utc).isoformat(), "checks": checks,
        "metrics": [{"id": f"disk-{n}", "label": f"Disk {n} used", "value": round(piles[f][1] / 1e9, 1), "max": round(piles[f][2] / 1e9, 1), "unit": "GB"}
                    for n, f in enumerate(folders, 1) if piles.get(f, (0, None))[1] is not None],
        "look": {"building": "barn", "colour": "#8a5a2b"},
    }


class Page(BaseHTTPRequestHandler):
    folders, token = [], ""

    def do_GET(self):
        if self.path != "/.well-known/homelab-status.json":
            return self.send_error(404)
        if self.token and not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {self.token}".encode()):
            return self.send_error(401)
        body = json.dumps(status(self.folders)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    Page.folders, Page.token = sys.argv[1:] or ["/"], os.environ.get("HOMELAB_STATUS_TOKEN", "")
    server = ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8091"))), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        measure(Page.folders)
        time.sleep(EVERY)
