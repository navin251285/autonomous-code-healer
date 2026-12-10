import pytest

from healer.config import DEFAULT_ALLOWED, DEFAULT_DENIED
from healer.policy import Policy


@pytest.fixture
def policy():
    return Policy(DEFAULT_ALLOWED, DEFAULT_DENIED, 3, 200)


@pytest.mark.parametrize("path", ["calc.go", "go.mod", "pkg/util.go", "src/App.tsx", "server.js", "app.py", "README.md"])
def test_common_source_files_may_be_changed(policy, path):
    assert policy.path_ok(path)


@pytest.mark.parametrize("path", [".env", "config/.env", "keys/server.pem", "tests/test_x.py", "test_app.py",
                                  "conftest.py", "../outside.py", "/etc/passwd.py", "image.png"])
def test_secrets_tests_and_unsafe_paths_stay_protected(policy, path):
    assert not policy.path_ok(path)
