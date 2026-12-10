"""The gate's baseline comes from the owner's known_failures list when one is set."""
from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, make_git_copy
from tests.test_e2e import FakeProposer, make_target


def _healer(tmp_path, known):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port())
    target.known_failures = known
    return Healer(target, FakeProposer(lambda files, feedback: "")), target


def test_known_failures_replace_the_measured_baseline(tmp_path):
    healer, _ = _healer(tmp_path, ["test_app.py::test_div_by_zero"])

    def must_not_run(wt):
        raise AssertionError("tests ran although known_failures is set")

    healer._run_tests = must_not_run
    assert healer._baseline(tmp_path, "any-sha") == {"test_app.py::test_div_by_zero"}


def test_without_known_failures_the_baseline_is_measured(tmp_path):
    healer, _ = _healer(tmp_path, None)
    calls = []

    def fake_run(wt):
        calls.append(wt)
        return {"test_app.py::test_only_measured"}, True, ""

    healer._run_tests = fake_run
    assert healer._baseline(tmp_path, "sha-1") == {"test_app.py::test_only_measured"}
    assert calls, "the measured path must run the tests"
