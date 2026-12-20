"""Evidence extracted from application logs."""
import re

TRACEBACK_START = "Traceback (most recent call last)"
# A request line in the app's log. Named groups: method, path, status. The default matches the
# common access-log format ("GET /calc?a=1 HTTP/1.1" 500). A target can set `access_log_pattern`
# for other formats, e.g. JSON logs.
DEFAULT_ACCESS_PATTERN = r'"(?P<method>GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) (?P<path>\S+) HTTP/[\d.]+" (?P<status>\d{3})'
ACCESS_GROUPS = ("method", "path", "status")
SAFE_METHODS = ("GET", "HEAD")  # only these are re-sent; others may change data


def access_pattern(pattern=None):
    """Compile an access-log pattern. Raises ValueError if it lacks the method, path or status group."""
    compiled = re.compile(pattern or DEFAULT_ACCESS_PATTERN)
    missing = [g for g in ACCESS_GROUPS if g not in compiled.groupindex]
    if missing:
        raise ValueError(f"access_log_pattern needs named groups: {', '.join(missing)}")
    return compiled


DEFAULT_ACCESS = access_pattern()


def _failed(line, pattern):
    m = pattern.search(line)
    return m if m and m.group("status").startswith("5") else None


def last_failing_request(text, pattern=DEFAULT_ACCESS):
    """Return the last request line whose response was a 5xx, or '' if none."""
    found = [line for line in text.splitlines() if _failed(line, pattern)]
    return found[-1].strip() if found else ""


def first_failing_request(text, pattern=DEFAULT_ACCESS):
    """Return the first request line whose response was a 5xx, or '' if none."""
    for line in text.splitlines():
        if _failed(line, pattern):
            return line.strip()
    return ""


def replayable_path(access_line, pattern=DEFAULT_ACCESS):
    """Return the path of a failing GET/HEAD request from a request line, or None.

    The healer re-sends this request after deploying a fix, to confirm the fix works.
    Requests with other methods are never re-sent, because they may change data.
    """
    m = _failed(access_line or "", pattern)
    if not m or m.group("method").upper() not in SAFE_METHODS or not m.group("path").startswith("/"):
        return None
    return m.group("path")


def last_traceback(text):
    """Return the last Python traceback in `text`, through its exception line. '' if none."""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith(TRACEBACK_START):
            start = i
    if start is None:
        return ""
    end = len(lines)
    for j in range(start + 1, len(lines)):
        # Frame and source lines are indented. The first unindented line is the exception.
        if lines[j] and not lines[j].startswith((" ", "\t")):
            end = j + 1
            break
    return "\n".join(lines[start:end])
