from healer.repo import Repo
from tests.helpers import FIXTURE, make_git_copy


def test_diff_with_wrong_hunk_counts_still_applies(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = src / "shop.py"
    original = target.read_text().splitlines(keepends=True)
    idx = next(i for i, line in enumerate(original) if "result = a / b" in line)
    old_line = original[idx]
    new_line = old_line.replace("/", "//")
    # Deliberately wrong hunk header: claims 9 lines where the hunk has 3.
    diff = (
        f"--- a/shop.py\n+++ b/shop.py\n@@ -{idx + 1},9 +{idx + 1},9 @@\n"
        f" {original[idx - 1]}-{old_line}+{new_line} {original[idx + 1]}"
    )
    sha = Repo(src, "bot <bot@localhost>").commit_diff(src, diff, "Repair: recount test", ["shop.py"], tmp_path / "scratch")
    assert len(sha) >= 7
    assert "//" in target.read_text()
