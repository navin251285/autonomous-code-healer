from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, make_git_copy
from tests.test_e2e import FakeProposer, make_target


class DeadApp:
    """Stands in for a process that keeps crashing."""
    def running(self):
        return False

    def healthy(self):
        return False

    def exit_status(self):
        return "exit code 1"

    def log_tail(self, n=30):
        return "Traceback (most recent call last):\n  File \"w.py\", line 1\nValueError: boom\n"

    def log_since_start(self):
        return self.log_tail()


def _healer(tmp_path, **overrides):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port(), **overrides)
    healer = Healer(target, FakeProposer(lambda f, b: ""))
    healer.app = DeadApp()
    healer._ensure_up = lambda: None
    return healer


def _kinds(healer):
    return [e["kind"] for e in healer.ledger.events()]


def test_crashes_during_backoff_do_not_open_incidents(tmp_path):
    healer = _healer(tmp_path, restart_backoff_s=60.0, max_crashes=5)
    healer.tick()
    healer.tick()
    healer.tick()
    assert _kinds(healer).count("incident_opened") == 1
    assert healer.crash_streak == 1


def test_backoff_grows_and_the_loop_stops_at_max_crashes(tmp_path):
    healer = _healer(tmp_path, restart_backoff_s=0.0, max_crashes=3, cooldown_s=0)
    for _ in range(10):
        healer.tick()
    kinds = _kinds(healer)
    assert kinds.count("incident_opened") == 3
    assert kinds.count("crash_loop") == 1
    assert healer.crash_streak == 3


def test_a_healthy_check_resets_the_crash_count(tmp_path):
    healer = _healer(tmp_path, restart_backoff_s=0.0, max_crashes=2)
    healer.tick()
    assert healer.crash_streak == 1
    healer.app = type("Up", (), {"running": lambda s: True, "healthy": lambda s: True,
                                 "new_log_text": lambda s: "", "log_tail": lambda s, n=30: ""})()
    healer._run_scheduled_tests = lambda: None
    healer._run_probes = lambda: None
    healer.tick()
    assert healer.crash_streak == 0
