from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, make_git_copy
from tests.test_e2e import FakeProposer, make_target


def test_repeated_crash_is_one_incident_when_budget_blocks_healing(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port(), max_model_calls_per_day=0)
    healer = Healer(target, FakeProposer(lambda f, b: ""))
    healer._ensure_up = lambda: None
    first = healer._incident("crash", "exited", "same traceback", sig="crash-sig")
    second = healer._incident("crash", "exited", "same traceback", sig="crash-sig")
    kinds = [e["kind"] for e in healer.ledger.events()]
    assert first is False and second is False
    assert kinds.count("incident_opened") == 1
    assert kinds.count("skipped") == 1
