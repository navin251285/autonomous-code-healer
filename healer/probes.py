"""Active probes: requests the healer sends to the app to check that it answers correctly."""
import urllib.error
import urllib.request

BODY_LIMIT = 2000


def fetch(url, timeout=5.0):
    """Return (status, body excerpt). Status is None when the app did not answer at all."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read(BODY_LIMIT).decode(errors="replace")
    except urllib.error.HTTPError as exc:  # must come before URLError: it is a subclass
        return exc.code, exc.read(BODY_LIMIT).decode(errors="replace")
    except (urllib.error.URLError, OSError, ValueError):
        return None, ""


def probe_failed(status):
    """A probe fails on a 5xx response or when the app does not answer."""
    return status is None or status >= 500
