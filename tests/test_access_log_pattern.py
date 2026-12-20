"""Apps log requests in different formats. `access_log_pattern` tells the healer how to read them."""
import pytest

from healer.agent import Healer
from healer.config import load_target
from healer.evidence import access_pattern, first_failing_request, replayable_path
from tests.helpers import FIXTURE, PYTHON, free_port, make_git_copy
from tests.test_e2e import FakeProposer, make_target

JSON_PATTERN = r'"method":"(?P<method>\w+)","url":"(?P<path>[^"]+)","status":(?P<status>\d+)'
JSON_LOG = (
    '{"time":"2026-12-20T17:00:00Z","level":"info","method":"GET","url":"/calc?a=1&b=2&op=add","status":200}\n'
    '{"time":"2026-12-20T17:00:01Z","level":"error","msg":"request failed",'
    '"err":"TypeError: Cannot read properties of undefined (reading \'fn\')","stack":"at compute (calc.js:12:20)"}\n'
    '{"time":"2026-12-20T17:00:01Z","level":"info","method":"GET","url":"/calc?a=1&b=2&op=pow","status":500}\n'
    '{"time":"2026-12-20T17:00:02Z","level":"info","method":"POST","url":"/record","status":503}\n'
)


def test_a_json_request_line_is_found_and_replayable():
    pattern = access_pattern(JSON_PATTERN)
    line = first_failing_request(JSON_LOG, pattern)
    assert '"url":"/calc?a=1&b=2&op=pow"' in line
    assert replayable_path(line, pattern) == "/calc?a=1&b=2&op=pow"


def test_a_failing_post_in_json_logs_is_not_replayed():
    pattern = access_pattern(JSON_PATTERN)
    post = JSON_LOG.splitlines()[-1]
    assert replayable_path(post, pattern) is None


def test_the_default_pattern_does_not_read_json_logs():
    assert first_failing_request(JSON_LOG) == ""


def test_a_pattern_without_the_named_groups_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="named groups: status"):
        access_pattern(r'"method":"(?P<method>\w+)","url":"(?P<path>[^"]+)"')
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = tmp_path / "t.toml"
    f.write_text(
        f'name = "x"\nrepo = "{src}"\nstate_dir = "{tmp_path / "state"}"\n'
        f'start_cmd = ["{PYTHON}", "app.py"]\ntest_cmd = ["{PYTHON}", "-m", "pytest"]\n'
        "access_log_pattern = '(?P<method>GET) (?P<path>\\S+)'\n"
    )
    with pytest.raises(ValueError, match="access_log_pattern"):
        load_target(f)


def test_an_error_in_json_logs_opens_an_incident_that_replays_its_request(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port(), error_patterns=['"level":"error"'],
                         access_log_pattern=JSON_PATTERN)
    healer = Healer(target, FakeProposer(lambda f, b: ""))
    healer.app = type("Log", (), {"new_log_text": lambda s: JSON_LOG})()
    seen = {}
    healer._incident = lambda kind, summary, evidence, sig=None, replay=None: seen.update(
        kind=kind, replay=replay, evidence=evidence)

    healer._scan_for_errors()

    assert seen["kind"] == "error"
    assert seen["replay"] == "/calc?a=1&b=2&op=pow"
    assert "TypeError" in seen["evidence"]
