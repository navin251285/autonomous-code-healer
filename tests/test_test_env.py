import sys

from healer.agent import run_tests
from healer.config import Target
from pathlib import Path


def _target(tmp_path, env):
    return Target(name="x", repo=tmp_path, state_dir=tmp_path / "s", start_cmd=["x"],
                  health_url="http://127.0.0.1:1/health",
                  test_cmd=[sys.executable, "-c", "import os,sys; sys.exit(0 if os.environ.get('HEALER_TEST_FLAG') == '1' else 1)"],
                  test_env=env)


def test_test_env_reaches_the_test_process(tmp_path):
    failed, finished, _ = run_tests(_target(tmp_path, {"HEALER_TEST_FLAG": "1"}), tmp_path)
    assert finished and failed == set()


def test_without_test_env_the_flag_is_missing(tmp_path):
    failed, finished, _ = run_tests(_target(tmp_path, {}), tmp_path)
    assert finished and failed  # exit 1 with no test ids
