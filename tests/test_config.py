import pytest

from healer.check import check_target
from healer.config import load_target
from tests.helpers import FIXTURE, PYTHON, free_port, git, make_git_copy

BASE = """
name = "shop"
repo = "{repo}"
state_dir = "{state}"
start_cmd = ["{py}", "app.py"]
health_url = "http://127.0.0.1:{port}/health"
test_cmd = ["{py}", "-m", "pytest", "-q"]

[env]
PORT = "{port}"
"""


def write_target(path, **fields):
    text = BASE.format(**fields)
    path.write_text(text)
    return path


def test_loads_a_valid_target(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=tmp_path / "state", py=PYTHON, port=1)
    t = load_target(f)
    assert t.name == "shop" and t.repo == src.resolve()
    assert t.failure_pattern.startswith("^FAILED")  # pytest default


def test_rejects_state_dir_inside_repo(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=src / ".healer", py=PYTHON, port=1)
    with pytest.raises(ValueError, match="outside the repo"):
        load_target(f)


def test_rejects_bad_failure_pattern(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=tmp_path / "state", py=PYTHON, port=1)
    f.write_text(f.read_text().replace('name = "shop"', 'name = "shop"\nfailure_pattern = "(unclosed"'))
    with pytest.raises(ValueError, match="invalid regular expression"):
        load_target(f)


def test_rejects_missing_required_keys(tmp_path):
    f = tmp_path / "t.toml"
    f.write_text('name = "x"\n')
    with pytest.raises(ValueError, match="missing required keys"):
        load_target(f)


def test_check_passes_for_a_healthy_target(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    f = write_target(tmp_path / "t.toml", repo=src, state=tmp_path / "state", py=PYTHON, port=free_port())
    t = load_target(f)
    results = check_target(t, require_key=False)
    failed = [name for name, ok, _ in results if not ok]
    assert failed == [], results
    names = [n for n, _, _ in results]
    assert "baseline tests" in names and "app starts and reports healthy" in names
    # The dry run leaves no branch or worktree behind in the user's repo.
    assert len(git(src, "branch", "--list").splitlines()) == 1  # only the original branch
    assert len(git(src, "worktree", "list").splitlines()) == 1


def test_check_reports_a_non_git_folder(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "app.py").write_text("print('hi')")
    f = write_target(tmp_path / "t.toml", repo=plain, state=tmp_path / "state", py=PYTHON, port=free_port())
    results = check_target(load_target(f), require_key=False)
    assert results[0][0] == "git repository" and results[0][1] is False
