from datetime import datetime, timezone

from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, make_git_copy
from tests.test_e2e import FakeProposer, make_target


def test_no_model_call_once_the_daily_budget_is_used(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port())
    target.max_model_calls_per_day = 1
    proposer = FakeProposer(lambda files, feedback: "")
    healer = Healer(target, proposer)
    today = datetime.now(timezone.utc).date().isoformat()
    healer.state["model_calls"] = {today: 1}
    ok, reason = healer._attempt("20990101000000-001", 1, "error", "summary", "evidence", None)
    assert not ok
    assert "daily model budget" in reason
    assert proposer.feedback_seen == []
