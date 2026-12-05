"""Read-only dashboard server: a static page plus JSON from the event log."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .events import Ledger

PAGE = Path(__file__).parent / "dashboard" / "index.html"


def make_handler(state_dir):
    ledger = Ledger(state_dir)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/status":
                self._json(ledger.read_status())
            elif path == "/api/events":
                self._json(ledger.events(limit=300))
            else:
                self._send(404, b"not found", "text/plain")

        def _json(self, body):
            self._send(200, json.dumps(body).encode(), "application/json")

        def _send(self, code, data, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    return Handler


def serve(state_dir, port, host="127.0.0.1"):
    server = ThreadingHTTPServer((host, port), make_handler(state_dir))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
