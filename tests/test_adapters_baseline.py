import json
from pathlib import Path

from healer.agent import Healer
from healer.config import FORMAT_FAILURE_PATTERNS, load_target
from tests.helpers import FIXTURE, free_port, git, make_git_copy
from tests.test_e2e import FIXED_SHOP, FakeProposer, kinds, make_target
import re

ID = dict(name="x")


def _ids(fmt, output):
    return {m.group(1).strip() for m in re.compile(FORMAT_FAILURE_PATTERNS[fmt], re.M).finditer(output)}


def test_jest_output_failure_names():
    out = "PASS src/a.test.js\nFAIL src/b.test.js\n  ● Console\n    log line\n  ● cart › adds items\n    expect\n  ● cart › removes items\n"
    assert _ids("jest", out) == {"cart › adds items", "cart › removes items"}


def test_go_output_failure_names():
    out = "--- FAIL: TestAdd (0.00s)\n    --- FAIL: TestAdd/negative (0.00s)\n--- PASS: TestSub (0.00s)\n"
    assert _ids("go", out) == {"TestAdd", "TestAdd/negative"}


def test_unknown_format_is_rejected(tmp_path):
    f = tmp_path / "t.toml"
    f.write_text(f'name = "x"\nrepo = "{tmp_path}"\nstate_dir = "{tmp_path / "s"}"\nstart_cmd = ["x"]\n'
                 f'test_cmd = ["x"]\nhealth_url = "http://127.0.0.1:1/health"\ntest_format = "rspec"\n')
    try:
        load_target(f)
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "test_format" in str(exc)


def test_context_puts_files_named_in_the_traceback_first(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    healer = Healer(make_target(tmp_path, src, free_port()), FakeProposer(lambda f, b: ""))
    wt = tmp_path / "wt"
    (wt / "pkg").mkdir(parents=True)
    (wt / "a_first.py").write_text("x = 1\n")
    (wt / "pkg" / "util.py").write_text("y = 2\n")
    evidence = '  File "pkg/util.py", line 3, in f\nValueError: boom\n'
    files = healer._context_files(wt, evidence)
    assert list(files)[0] == "pkg/util.py"


def test_baseline_comes_from_the_last_passing_commit(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    ident = ["-c", "user.name=t", "-c", "user.email=t@localhost"]
    good = (src / "shop.py").read_text()
    (src / "shop.py").write_text(FIXED_SHOP)
    git(src, *ident, "commit", "-qam", "good version")
    (src / "shop.py").write_text(good)
    git(src, *ident, "commit", "-qam", "buggy version")
    head = git(src, "rev-parse", "HEAD").strip()
    healer = Healer(make_target(tmp_path, src, free_port()), FakeProposer(lambda f, b: ""))
    assert healer._baseline(src, head) == set()
    assert "baseline_from" in kinds(healer)
