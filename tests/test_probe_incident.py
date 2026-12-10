import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, make_git_copy
from tests.test_e2e import FakeProposer, kinds, make_target


class Broken(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"boom"
        self.send_response(500)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_a_500_from_a_probe_opens_an_incident_without_any_log_line(tmp_path):
    srv = HTTPServer(("127.0.0.1", 0), Broken)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        src = make_git_copy(FIXTURE, tmp_path / "src")
        base = f"http://127.0.0.1:{srv.server_port}"
        target = make_target(tmp_path, src, free_port(), probes=["/calc?a=3&b=4&op=mul"],
                             max_model_calls_per_day=0)
        target.health_url = base + "/health"
        healer = Healer(target, FakeProposer(lambda f, b: ""))
        healer._ensure_up = lambda: None
        healer.app = type("Up", (), {"log_tail": lambda s, n=30: "", "running": lambda s: True,
                                     "healthy": lambda s: True, "new_log_text": lambda s: ""})()
        healer._run_probes()
        events = healer.ledger.events()
        opened = [e for e in events if e["kind"] == "incident_opened"]
        assert len(opened) == 1 and "/calc?a=3&b=4&op=mul returned 500" in opened[0]["summary"]
        assert "incident_escalated" in kinds(healer)  # budget is 0: no model call was made
    finally:
        srv.shutdown()
