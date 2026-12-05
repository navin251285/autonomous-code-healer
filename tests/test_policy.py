from healer.config import DEFAULT_ALLOWED, DEFAULT_DENIED
from healer.policy import Policy, changed_files, changed_lines

DIFF_SHOP = """--- a/shop.py
+++ b/shop.py
@@ -1,2 +1,3 @@
 a = 1
-b = 2
+b = 3
+c = 4
"""

DIFF_TEST = """--- a/tests/test_shop.py
+++ b/tests/test_shop.py
@@ -1 +1 @@
-assert False
+assert True
"""

DIFF_ENV = """--- a/.env
+++ b/.env
@@ -1 +1 @@
-KEY=old
+KEY=new
"""


def policy(**kw):
    base = dict(allowed=DEFAULT_ALLOWED, denied=DEFAULT_DENIED, max_files=3, max_lines=200)
    base.update(kw)
    return Policy(**base)


def test_parses_files_and_line_counts():
    assert changed_files(DIFF_SHOP) == ["shop.py"]
    assert changed_lines(DIFF_SHOP) == 3  # one removed, two added


def test_accepts_a_normal_source_change():
    assert policy().check(DIFF_SHOP) == []


def test_refuses_to_touch_tests():
    violations = policy().check(DIFF_TEST)
    assert any("tests/test_shop.py" in v for v in violations)


def test_refuses_to_touch_env_files():
    violations = policy().check(DIFF_ENV)
    assert any(".env" in v for v in violations)


def test_refuses_path_traversal():
    assert not policy().path_ok("../outside.py")
    assert not policy().path_ok("/etc/passwd")


def test_size_limits():
    assert any("too many changed lines" in v for v in policy(max_lines=2).check(DIFF_SHOP))
    assert any("too many files" in v for v in policy(max_files=0).check(DIFF_SHOP))
