import sys

from healer.evidence import last_traceback
from healer.supervisor import AppProcess

LOG = """starting
Traceback (most recent call last):
  File "app.py", line 3, in run
    return 1 / 0
ZeroDivisionError: division by zero
after
Traceback (most recent call last):
  File "app.py", line 9, in handler
    ledger.append(op, a, b)
TypeError: append() missing 1 required positional argument: 'result'
"""


def test_last_traceback_is_the_final_block_through_the_exception_line():
    tb = last_traceback(LOG)
    assert tb.startswith("Traceback (most recent call last):")
    assert "ledger.append" in tb
    assert "ZeroDivisionError" not in tb
    assert tb.endswith("result'")


def test_no_traceback_gives_empty_string():
    assert last_traceback("just a normal log line\nanother line\n") == ""


def test_exit_status_reports_the_exit_code(tmp_path):
    app = AppProcess([sys.executable, "-c", "import sys; sys.exit(3)"], tmp_path,
                     tmp_path / "app.log", "http://127.0.0.1:1/health")
    app.start()
    app.proc.wait(timeout=20)
    assert app.exit_status() == "exit code 3"


def test_last_failing_request_finds_the_5xx_access_line():
    from healer.evidence import last_failing_request
    log = (
        '127.0.0.1 - - [10/Dec/2026 14:00:00] "GET /calc?a=1&b=2&op=add HTTP/1.1" 200 -\n'
        '127.0.0.1 - - [10/Dec/2026 14:00:05] "GET /calc?a=1&b=0&op=div HTTP/1.1" 500 -\n'
        '127.0.0.1 - - [10/Dec/2026 14:00:06] "GET /health HTTP/1.1" 200 -\n'
    )
    assert last_failing_request(log) == '127.0.0.1 - - [10/Dec/2026 14:00:05] "GET /calc?a=1&b=0&op=div HTTP/1.1" 500 -'
    assert last_failing_request('"GET /ok HTTP/1.1" 200 -') == ""
