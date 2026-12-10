"""Kill switch, deploy-rate limit, and model budget."""
import json
from pathlib import Path

from healer.agent import Healer
from tests.helpers import FIXTURE, free_port, git, http_get, make_git_copy, diff_for
from tests.test_e2e import FIXED_SHOP, FakeProposer, kinds, make_target


def fixed(files, feedback):
    return diff_for("shop.py", files["shop.py"], FIXED_SHOP)


def test_pause_file_stops_healing_until_removed(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    port = free_port()
    proposer = FakeProposer(fixed)
    healer = Healer(make_target(tmp_path, src, port), proposer)
    healer.start()
    try:
        http_get(port, "/divide?a=1&b=0")       # production failure
        healer.pause_file.write_text("test")
        healer.tick()
        assert "incident_opened" not in kinds(healer)
        assert proposer.feedback_seen == []      # the model was not called

        healer.pause_file.unlink()
        healer.tick()
        assert "promoted" in kinds(healer)
        assert http_get(port, "/divide?a=1&b=0")[0] == 400
    finally:
        healer.stop()


def test_deploy_rate_limit_blocks_healing_and_escalates(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    port = free_port()
    proposer = FakeProposer(fixed)
    healer = Healer(make_target(tmp_path, src, port, max_deploys_per_hour=0), proposer)
    healer.start()
    try:
        http_get(port, "/divide?a=1&b=0")
        healer.tick()
        escalated = [e for e in healer.ledger.events() if e["kind"] == "incident_escalated"]
        assert escalated and "deploy limit reached" in escalated[-1]["last_feedback"]
        assert proposer.feedback_seen == []       # no model call was made
        assert healer.app.healthy()               # the app stays up
    finally:
        healer.stop()


def test_daily_model_budget_is_enforced(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    port = free_port()
    proposer = FakeProposer(fixed)
    healer = Healer(make_target(tmp_path, src, port, max_model_calls_per_day=0), proposer)
    healer.start()
    try:
        http_get(port, "/divide?a=1&b=0")
        healer.tick()
        escalated = [e for e in healer.ledger.events() if e["kind"] == "incident_escalated"]
        assert escalated and "daily model budget reached" in escalated[-1]["last_feedback"]
        assert proposer.feedback_seen == []
    finally:
        healer.stop()


def test_model_calls_are_counted(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    port = free_port()
    healer = Healer(make_target(tmp_path, src, port), FakeProposer(fixed))
    healer.start()
    try:
        http_get(port, "/divide?a=1&b=0")
        healer.tick()
        counts = json.loads(Path(healer.t.budget_file).read_text())
        assert sum(counts.values()) == 1
    finally:
        healer.stop()
