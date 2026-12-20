"""After a deploy, the healer re-sends the request that failed, and keeps the fix only if it now works.

An external kill (a signal, no traceback) is restarted without asking the model for a code change.
"""
import os
import signal
import time

from healer.agent import Healer
from healer.evidence import replayable_path
from tests.helpers import FIXTURE, diff_for, free_port, git, http_get, make_git_copy
from tests.test_e2e import FIXED_SHOP, FakeProposer, kinds, make_target


def events_of(healer, kind):
    return [e for e in healer.ledger.events() if e["kind"] == kind]


def test_a_fix_that_passes_tests_but_not_the_failing_request_is_rolled_back(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    base = git(src, "rev-parse", "HEAD").strip()
    port = free_port()
    # Passes the test gate (it changes nothing the tests see) but does not fix the bug.
    no_op = lambda files, fb: diff_for("shop.py", files["shop.py"], "# reviewed\n" + files["shop.py"])
    healer = Healer(make_target(tmp_path, src, port, max_attempts=1), FakeProposer(no_op))
    healer.start()
    try:
        assert http_get(port, "/divide?a=1&b=0")[0] == 500
        healer.tick()

        assert "gate_passed" in kinds(healer)
        replayed = events_of(healer, "replayed")
        assert replayed and replayed[0]["request"] == "GET /divide?a=1&b=0" and replayed[0]["ok"] is False
        assert "rollback" in kinds(healer)
        assert "promoted" not in kinds(healer)
        assert "incident_escalated" in kinds(healer)
        assert healer.state["good_sha"] == base
        assert "# reviewed" not in (healer.live / "shop.py").read_text()  # live is back on the old code
        assert healer.app.healthy()
    finally:
        healer.stop()


def test_a_real_fix_is_confirmed_by_re_sending_the_failing_request(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    port = free_port()
    proposer = FakeProposer(lambda files, fb: diff_for("shop.py", files["shop.py"], FIXED_SHOP))
    healer = Healer(make_target(tmp_path, src, port), proposer)
    healer.start()
    try:
        http_get(port, "/divide?a=1&b=0")
        healer.tick()

        replayed = events_of(healer, "replayed")
        assert replayed and replayed[-1]["ok"] is True and replayed[-1]["status"] == 400
        assert "promoted" in kinds(healer) and "incident_resolved" in kinds(healer)
    finally:
        healer.stop()


def test_an_external_kill_is_restarted_without_a_code_change(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    base = git(src, "rev-parse", "HEAD").strip()
    port = free_port()
    proposer = FakeProposer(lambda files, fb: "")
    healer = Healer(make_target(tmp_path, src, port), proposer)
    healer.start()
    try:
        os.killpg(healer.app.proc.pid, signal.SIGKILL)
        deadline = time.time() + 5
        while healer.app.running() and time.time() < deadline:
            time.sleep(0.05)

        healer.tick()

        assert "restarted" in kinds(healer)
        assert "incident_opened" not in kinds(healer)
        assert proposer.feedback_seen == []  # the model was never asked
        assert healer.app.healthy()
        assert healer.state["good_sha"] == base
        assert http_get(port, "/divide?a=6&b=3") == (200, {"result": 2.0})
    finally:
        healer.stop()


def test_a_traceback_from_an_earlier_run_does_not_turn_a_kill_into_a_code_crash(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    port = free_port()
    proposer = FakeProposer(lambda files, fb: "")
    healer = Healer(make_target(tmp_path, src, port), proposer)
    healer.start()
    try:
        assert http_get(port, "/divide?a=1&b=0")[0] == 500  # leaves a traceback in the log
        assert "Traceback" in healer.app.log_tail(400)
        assert healer.app.restart(20)  # e.g. a deploy: the old traceback stays in the log file
        os.killpg(healer.app.proc.pid, signal.SIGKILL)
        deadline = time.time() + 5
        while healer.app.running() and time.time() < deadline:
            time.sleep(0.05)

        healer.tick()

        assert "restarted" in kinds(healer)
        assert "incident_opened" not in kinds(healer)
        assert proposer.feedback_seen == []
        assert healer.app.healthy()
    finally:
        healer.stop()


def test_the_request_replayed_is_the_one_that_hit_the_error_not_a_later_5xx(tmp_path):
    # A gateway log: the empty-input crash, then a correct 502 for a different, upstream failure.
    log = (
        "[2026-12-20 16:34:05,100] ERROR in app: Exception on /api/calc [GET]\n"
        "Traceback (most recent call last):\n"
        '  File "gateway_app.py", line 64, in api_calc\n'
        "ValueError: could not convert string to float: ''\n"
        '127.0.0.1 - - [20/Dec/2026 16:34:05] "GET /api/calc?a=&b=3&op=add HTTP/1.1" 500 -\n'
        "[2026-12-20 16:34:06,200] WARNING in gateway_app: history-service returned 500\n"
        '127.0.0.1 - - [20/Dec/2026 16:34:06] "GET /api/history?limit=all HTTP/1.1" 502 -\n'
    )
    src = make_git_copy(FIXTURE, tmp_path / "src")
    healer = Healer(make_target(tmp_path, src, free_port(), error_patterns=["Exception on"]),
                    FakeProposer(lambda f, b: ""))
    healer.app = type("Log", (), {"new_log_text": lambda s: log})()
    seen = {}
    healer._incident = lambda kind, summary, evidence, sig=None, replay=None: seen.update(
        replay=replay, evidence=evidence)

    healer._scan_for_errors()

    assert seen["replay"] == "/api/calc?a=&b=3&op=add"
    assert "GET /api/calc?a=&b=3&op=add" in seen["evidence"]


def test_only_get_and_head_requests_are_replayed():
    line = '127.0.0.1 - - [20/Dec/2026 13:01:48] "GET /calc?a=1&b=0&op=div HTTP/1.1" 500 -'
    assert replayable_path(line) == "/calc?a=1&b=0&op=div"
    assert replayable_path(line.replace("GET", "HEAD")) == "/calc?a=1&b=0&op=div"
    assert replayable_path(line.replace("GET", "POST")) is None
    assert replayable_path("no access line here") is None
    assert replayable_path("") is None
