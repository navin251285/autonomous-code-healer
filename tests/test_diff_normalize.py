from healer.proposer import extract_diff, normalize_diff
from healer.repo import Repo
from tests.helpers import git, make_git_copy, FIXTURE


def test_blank_context_lines_get_their_leading_space():
    diff = "--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n a = 1\n\n-b = 2\n+b = 3\n"
    assert normalize_diff(diff) == "--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n a = 1\n \n-b = 2\n+b = 3\n"


def test_trailing_blank_lines_are_removed_not_turned_into_context():
    diff = "--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n a = 1\n-b = 2\n+b = 3\n\n\n"
    assert normalize_diff(diff).endswith("+b = 3\n")


def test_extract_diff_from_a_fenced_reply_is_normalised():
    reply = "Here is the fix.\n```diff\n--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n a = 1\n-b = 2\n+b = 3\n\n```\n"
    assert extract_diff(reply).endswith("+b = 3\n")


def test_model_diff_with_blank_context_and_wrong_counts_applies(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    (src / "mod.py").write_text("a = 1\n\nb = 2\n")
    git(src, "-c", "user.name=t", "-c", "user.email=t@localhost", "add", "mod.py")
    git(src, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-qm", "setup")
    # Model-style reply: the blank context line has no leading space and the hunk count is wrong.
    reply = "```diff\n--- a/mod.py\n+++ b/mod.py\n@@ -1,9 +1,9 @@\n a = 1\n\n-b = 2\n+b = 3\n```\n"
    applied = extract_diff(reply)
    Repo(src, "bot <bot@localhost>").commit_diff(src, applied, "Repair test", ["mod.py"], tmp_path / "scratch")
    assert (src / "mod.py").read_text() == "a = 1\n\nb = 3\n"
