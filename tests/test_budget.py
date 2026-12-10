import json
from datetime import datetime, timezone
from pathlib import Path

from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, make_git_copy
from tests.test_e2e import FakeProposer, make_target


def _today():
    return datetime.now(timezone.utc).date().isoformat()


def test_no_model_call_once_the_daily_budget_is_used(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port())
    target.max_model_calls_per_day = 1
    proposer = FakeProposer(lambda files, feedback: "")
    healer = Healer(target, proposer)
    Path(target.budget_file).write_text(json.dumps({_today(): 1}))
    ok, reason = healer._attempt("20990101000000-001", 1, "error", "summary", "evidence", None)
    assert not ok
    assert "daily model budget" in reason
    assert proposer.feedback_seen == []


def test_budget_is_shared_by_targets_that_name_the_same_file(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    shared = tmp_path / "shared_budget.json"
    first = make_target(tmp_path / "a", src, free_port(), max_model_calls_per_day=2)
    second = make_target(tmp_path / "b", src, free_port(), max_model_calls_per_day=2)
    first.budget_file = second.budget_file = str(shared)
    one = Healer(first, FakeProposer(lambda f, b: ""))
    two = Healer(second, FakeProposer(lambda f, b: ""))
    one._count_model_call()
    two._count_model_call()
    assert json.loads(shared.read_text()) == {_today(): 2}
    assert one._limit_reason() and "2 calls today" in one._limit_reason()
    assert two._limit_reason() and "2 calls today" in two._limit_reason()
