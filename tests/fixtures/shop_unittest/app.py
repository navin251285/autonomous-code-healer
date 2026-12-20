"""Tiny HTTP app used as a healing target. Standard library only."""
import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from shop import handle_divide


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/health":
            return self._send(200, {"status": "ok"})
        if url.path == "/divide":
            try:
                status, body = handle_divide(parse_qs(url.query))
            except Exception:
                traceback.print_exc()  # goes to the app log, where the healer looks
                return self._send(500, {"error": "internal error"})
            return self._send(status, body)
        self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        # Access log like a real server, minus the health checks.
        if not self.path.startswith("/health"):
            super().log_message(fmt, *args)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
