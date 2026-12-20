"""End-to-end: a real app crashes or breaks, the healer detects it, fixes it, and keeps it up."""
from healer.agent import Healer
from healer.config import Target
import pytest

from tests.helpers import FIXTURE, FIXTURE_UNITTEST, PYTHON, diff_for, free_port, git, http_get, make_git_copy

# Three different test setups. The healer must work with all of them unchanged.
SUITES = {
    "pytest": dict(fixture=FIXTURE, test_cmd=[PYTHON, "-m", "pytest", "-q"], failure_pattern=r"^FAILED (\S+::\S+)"),
    "unittest": dict(fixture=FIXTURE_UNITTEST, test_cmd=[PYTHON, "-m", "unittest", "discover", "-q"],
                    failure_pattern=r"^(?:FAIL|ERROR): (\S+) \("),
    "exit-code-only": dict(fixture=FIXTURE_UNITTEST, test_cmd=[PYTHON, "-m", "unittest", "discover", "-q"],
                          failure_pattern=r"(?!)"),  # the runner prints no ids: exit code decides
}

FIXED_SHOP = '''"""Request handling for the demo shop app. Kept free of HTTP so it is easy to test."""


def handle_divide(query):
    a = float(query["a"][0])
    b = float(query["b"][0])
    if b == 0:
        return 400, {"error": "division by zero"}
    result = a / b
    return 200, {"result": result}
'''

ROUNDED_SHOP = FIXED_SHOP.replace("result = a / b", "result = round(a / b, 2)")


class FakeProposer:
    """Stands in for the LLM. `make(files, feedback)` returns a unified diff."""

    def __init__(self, make):
        self.make = make
        self.feedback_seen = []

    def propose(self, task, evidence, files, feedback=None, tests=None):
        self.feedback_seen.append(feedback)
        self.tests_seen = tests or {}
        return self.make(files, feedback)


def make_target(tmp_path, repo, port, suite="pytest", **overrides):
    t = Target(
        name="shop",
        repo=repo,
        state_dir=tmp_path / "state",
        start_cmd=[PYTHON, "app.py"],
        health_url=f"http://127.0.0.1:{port}/health",
        test_cmd=SUITES[suite]["test_cmd"],
        failure_pattern=SUITES[suite]["failure_pattern"],
        env={"PORT": str(port)},
        check_interval_s=0.1,
        ready_timeout_s=20,
        verify_window_s=0.5,
        test_timeout_s=60,
        cooldown_s=60,
        max_attempts=2,
        budget_file=str(tmp_path / "budget.json"),
    )
    for key, value in overrides.items():
        setattr(t, key, value)
    return t


def kinds(healer):
    return [e["kind"] for e in healer.ledger.events()]


@pytest.mark.parametrize("suite", list(SUITES))
def test_heals_a_crash_and_keeps_the_app_up(tmp_path, suite):
    src = make_git_copy(SUITES[suite]["fixture"], tmp_path / "src")
    base = git(src, "rev-parse", "HEAD").strip()
    port = free_port()
    proposer = FakeProposer(lambda files, fb: diff_for("shop.py", files["shop.py"], FIXED_SHOP))
    healer = Healer(make_target(tmp_path, src, port, suite=suite), proposer)
    healer.start()
    try:
        assert healer.app.healthy()
        assert http_get(port, "/divide?a=1&b=0")[0] == 500  # the production failure

        healer.tick()  # detect the traceback, propose, gate, promote

        status, body = http_get(port, "/divide?a=1&b=0")
        assert status == 400 and "error" in body  # healed, app still up
        assert http_get(port, "/divide?a=6&b=3") == (200, {"result": 2.0})

        for kind in ("detected", "incident_opened", "proposed", "gate_passed", "promoted", "incident_resolved"):
            assert kind in kinds(healer), kind
        assert healer.state["good_sha"] != base
        assert "if b == 0" in (healer.live / "shop.py").read_text()
        # The user's repo branch is untouched; the healed commit lives on a heal/ branch.
        assert git(src, "rev-parse", "HEAD").strip() == base
        assert "heal/" in git(src, "branch", "--list", "heal/*")
    finally:
        healer.stop()


def test_refuses_to_edit_tests_and_keeps_last_good_version_running(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    base = git(src, "rev-parse", "HEAD").strip()
    port = free_port()
    edit_tests = (
        "--- a/tests/test_shop.py\n+++ b/tests/test_shop.py\n"
        "@@ -0,0 +1 @@\n+assert True\n"
    )
    proposer = FakeProposer(lambda files, fb: edit_tests)
    healer = Healer(make_target(tmp_path, src, port), proposer)
    healer.start()
    try:
        http_get(port, "/divide?a=1&b=0")
        healer.tick()

        assert "rejected" in kinds(healer)
        assert "incident_escalated" in kinds(healer)
        assert healer.state["good_sha"] == base  # nothing was promoted
        assert healer.app.healthy()  # the app is still up
        assert any("policy rejected" in (fb or "") for fb in proposer.feedback_seen[1:])
    finally:
        healer.stop()


def test_failing_patch_never_reaches_live(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    base = git(src, "rev-parse", "HEAD").strip()
    port = free_port()
    broken = FIXED_SHOP.replace("return 200, {\"result\": result}", "return 200, {\"result\": 0}")
    proposer = FakeProposer(lambda files, fb: diff_for("shop.py", files["shop.py"], broken))
    healer = Healer(make_target(tmp_path, src, port, max_attempts=1), proposer)
    healer.start()
    try:
        http_get(port, "/divide?a=1&b=0")
        healer.tick()

        assert "gate_failed" in kinds(healer)
        assert "promoted" not in kinds(healer)
        assert healer.state["good_sha"] == base
        assert "if b == 0" not in (healer.live / "shop.py").read_text()  # live still has the old code
        assert healer.app.healthy()
    finally:
        healer.stop()


def test_new_requirement_from_a_file_is_implemented(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    req_dir = tmp_path / "requirements"
    req_dir.mkdir()
    (req_dir / "round.md").write_text("Division results must be rounded to 2 decimal places.")
    port = free_port()
    proposer = FakeProposer(lambda files, fb: diff_for("shop.py", files["shop.py"], ROUNDED_SHOP))
    target = make_target(tmp_path, src, port, requirements_dir=req_dir)
    healer = Healer(target, proposer)
    healer.start()
    try:
        healer.tick()  # the requirement is picked up and implemented

        assert "promoted" in kinds(healer)
        assert http_get(port, "/divide?a=1&b=3") == (200, {"result": 0.33})
        healer.tick()  # processed once; a second tick must not re-run it
        assert kinds(healer).count("incident_opened") == 1
    finally:
        healer.stop()
