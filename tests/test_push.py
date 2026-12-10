"""A committed heal branch is pushed to the remote, and a failed push does not raise."""
from healer.repo import Repo
from tests.helpers import FIXTURE, git, make_git_copy


def test_push_branch_publishes_to_origin(tmp_path):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", "-q", str(remote))
    src = make_git_copy(FIXTURE, tmp_path / "src")
    git(src, "remote", "add", "origin", str(remote))
    git(src, "checkout", "-q", "-b", "heal/test-a1")
    (src / "notes.md").write_text("A small change on a heal branch.\n")
    git(src, "add", "notes.md")
    git(src, "-c", "user.name=code-healer", "-c", "user.email=healer@localhost", "commit", "-q", "-m", "Repair test")
    ok, _ = Repo(src).push_branch("heal/test-a1")
    assert ok
    assert "refs/heads/heal/test-a1" in git(tmp_path, "ls-remote", str(remote))


def test_push_failure_is_reported_not_raised(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    git(src, "remote", "add", "origin", str(tmp_path / "missing.git"))
    git(src, "branch", "heal/test-a2")
    ok, detail = Repo(src).push_branch("heal/test-a2")
    assert not ok and detail
