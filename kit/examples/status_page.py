"""A status page for Lanternkeep, in Python. Needs nothing but Python itself.

Copy this file into your project and call serve() once, or use status() in your own web framework:

    @app.get("/.well-known/homelab-status.json")          # FastAPI
    def homelab_status(): return status()
"""
import hmac
import json
import os
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("HOMELAB_STATUS_TOKEN", "")   # optional: empty means no token
last_sync = time.time()                              # your program sets this when its work succeeds


def status() -> dict:
    """Look at what your program already knows. Don't start slow work here."""
    late = time.time() - last_sync > 3 * 3600
    return {
        "contract": 1,
        "id": "my-project",                          # never change this
        "name": "My project",
        "status": "degraded" if late else "ok",      # ok, degraded, down or unknown
        "summary": "The data is getting old" if late else "Everything is up to date",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": [{
            "id": "sync", "label": "Data updates", "status": "degraded" if late else "ok",
            "message": "No update for more than 3 hours" if late else "Updated on time",
            "affects": "You see old data", "try": "Check the internet connection, then restart My project",
            "checked_at": datetime.fromtimestamp(last_sync, timezone.utc).isoformat(),
        }],
        "metrics": [{"id": "threads", "label": "Running threads", "value": threading.active_count()}],
    }


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/.well-known/homelab-status.json":
            return self.send_error(404)
        if TOKEN and not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {TOKEN}".encode()):
            return self.send_error(401)
        body = json.dumps(status()).encode()
        self.send_response(200)                      # always 200, also when the status is "down"
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def serve(port: int = 8090, host: str = "127.0.0.1") -> None:
    threading.Thread(target=ThreadingHTTPServer((host, port), Page).serve_forever, daemon=True).start()


if __name__ == "__main__":
    serve(int(os.environ.get("PORT", "8090")))
    while True:                                      # your real program goes here
        last_sync = time.time()
        time.sleep(60)
