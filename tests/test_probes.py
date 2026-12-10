import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from healer.probes import fetch, probe_failed


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        code = 500 if self.path.startswith("/boom") else 200
        body = b"something broke" if code == 500 else b"ok"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_probe_failed_on_5xx_or_no_answer_only():
    assert probe_failed(500) and probe_failed(503)
    assert probe_failed(None)
    assert not probe_failed(200) and not probe_failed(404)


def test_fetch_returns_status_and_body_for_errors_and_successes():
    srv = _server()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        assert fetch(base + "/ok") == (200, "ok")
        assert fetch(base + "/boom") == (500, "something broke")
    finally:
        srv.shutdown()


def test_fetch_reports_no_answer_when_nothing_listens():
    srv = _server()
    port = srv.server_port
    srv.shutdown()
    srv.server_close()
    assert fetch(f"http://127.0.0.1:{port}/ok") == (None, "")
