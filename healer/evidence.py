"""Evidence extracted from application logs."""

TRACEBACK_START = "Traceback (most recent call last)"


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
