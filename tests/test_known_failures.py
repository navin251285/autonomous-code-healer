import pytest

from healer.check import check_target
from healer.config import load_target
from tests.helpers import FIXTURE, PYTHON, free_port, make_git_copy
from tests.test_config import write_target


def add_key(f, line):
    # Top-level keys must come before the [env] table, or TOML puts them under [env].
    text = f.read_text()
    f.write_text(text.replace("\n[env]", "\n" + line + "\n\n[env]", 1))


def test_known_failures_loads_as_a_list(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=tmp_path / "state", py=PYTHON, port=1)
    add_key(f, 'known_failures = ["tests/test_x.py::test_a"]')
    assert load_target(f).known_failures == ["tests/test_x.py::test_a"]


def test_known_failures_defaults_to_unset(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=tmp_path / "state", py=PYTHON, port=1)
    assert load_target(f).known_failures is None


def test_known_failures_must_be_a_list_of_strings(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=tmp_path / "state", py=PYTHON, port=1)
    add_key(f, 'known_failures = "test_a"')
    with pytest.raises(ValueError, match="known_failures must be a list"):
        load_target(f)


def test_check_flags_failures_missing_from_known_failures(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=tmp_path / "state", py=PYTHON, port=free_port())
    add_key(f, "known_failures = []")
    results = check_target(load_target(f), require_key=False)
    names = {n: ok for n, ok, _ in results}
    if "baseline failures listed" in names:
        # The fixture has failing tests at HEAD, and none are listed, so the check must fail.
        assert names["known failures cover HEAD"] is False
    else:
        assert names["known failures cover HEAD"] is True
