from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, make_git_copy
from tests.test_e2e import FakeProposer, make_target


def _healer(tmp_path, every=300.0, known=None):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port())
    target.test_every_s = every
    target.known_failures = known
    healer = Healer(target, FakeProposer(lambda files, feedback: ""))
    healer.state["good_sha"] = "sha-good"
    return healer


def _record(healer, calls):
    healer._incident = lambda kind, summary, evidence, sig=None: calls.append((kind, summary))


def test_new_failure_opens_a_tests_incident(tmp_path):
    healer = _healer(tmp_path)
    calls = []
    _record(healer, calls)
    healer._baseline = lambda wt, sha: {"test_old"}
    healer._run_tests = lambda wt: ({"test_old", "test_new"}, True, "FAILED test_new")
    healer._run_scheduled_tests()
    assert calls and calls[0][0] == "tests" and "test_new" in calls[0][1]


def test_known_failures_do_not_open_an_incident(tmp_path):
    healer = _healer(tmp_path)
    calls = []
    _record(healer, calls)
    healer._baseline = lambda wt, sha: {"test_old"}
    healer._run_tests = lambda wt: ({"test_old"}, True, "")
    healer._run_scheduled_tests()
    assert calls == []


def test_runs_only_once_per_interval(tmp_path):
    healer = _healer(tmp_path, every=300.0)
    runs = []
    healer._baseline = lambda wt, sha: set()
    healer._run_tests = lambda wt: (runs.append(1) or (set(), True, ""))
    healer._run_scheduled_tests()
    healer._run_scheduled_tests()
    assert len(runs) == 1


def test_disabled_when_interval_is_zero(tmp_path):
    healer = _healer(tmp_path, every=0)
    runs = []
    healer._run_tests = lambda wt: (runs.append(1) or (set(), True, ""))
    healer._run_scheduled_tests()
    assert runs == []
