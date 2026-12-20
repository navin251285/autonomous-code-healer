"""Evidence extracted from application logs."""
import re

TRACEBACK_START = "Traceback (most recent call last)"
ACCESS_5XX = re.compile(r'"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) (\S+) HTTP/[\d.]+" 5\d\d')
SAFE_METHODS = ("GET", "HEAD")  # only these are re-sent; others may change data


def last_failing_request(text):
    """Return the last access-log line whose response was a 5xx, or '' if none."""
    found = [line for line in text.splitlines() if ACCESS_5XX.search(line)]
    return found[-1].strip() if found else ""


def first_failing_request(text):
    """Return the first access-log line whose response was a 5xx, or '' if none."""
    for line in text.splitlines():
        if ACCESS_5XX.search(line):
            return line.strip()
    return ""


def replayable_path(access_line):
    """Return the path of a failing GET/HEAD request from an access-log line, or None.

    The healer re-sends this request after deploying a fix, to confirm the fix works.
    Requests with other methods are never re-sent, because they may change data.
    """
    m = ACCESS_5XX.search(access_line or "")
    if not m or m.group(1) not in SAFE_METHODS or not m.group(2).startswith("/"):
        return None
    return m.group(2)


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
