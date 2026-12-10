"""Checks run before anything is pushed to a remote.

Blocks dotfiles (.env and similar), key files, secrets in added lines, and personal email
addresses in commit metadata or content. The matched text is never reported, only the kind
of problem and the file it was found in.
"""
import re
from pathlib import PurePosixPath

KEY_FILE_PATTERNS = ["*.pem", "*.key", "*.p12", "*.pfx"]

SECRET_PATTERNS = {
    "Anthropic API key": r"sk-ant-[A-Za-z0-9_-]{10,}",
    "GitHub token": r"\b(?:gho|ghp|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}",
    "AWS access key": r"\bAKIA[0-9A-Z]{16}\b",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "credential assignment": r"(?i)\b(?:api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}",
}

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,}|localhost)")
PLACEHOLDER_DOMAINS = {"localhost", "example.com", "example.org"}
# Attribution address required in commit messages; not a personal address.
ALLOWED_ADDRESSES = {"noreply@anthropic.com"}


def path_problems(paths):
    problems = []
    for p in paths:
        parts = PurePosixPath(p).parts
        if any(part.startswith(".") for part in parts):
            problems.append(f"dotfile in commit: {p}")
        elif any(PurePosixPath(p).match(pat) for pat in KEY_FILE_PATTERNS):
            problems.append(f"key file in commit: {p}")
    return problems


def content_problems(added_text, metadata_text):
    problems = []
    for name, pattern in SECRET_PATTERNS.items():
        if re.search(pattern, added_text):
            problems.append(f"possible {name} in added lines")
    for text in (added_text, metadata_text):
        for m in EMAIL.finditer(text):
            if m.group(1) not in PLACEHOLDER_DOMAINS and m.group(0) not in ALLOWED_ADDRESSES:
                problems.append("personal email address in commit or content")
                break
    return problems


def check_publication(paths, added_text, metadata_text):
    """Return a list of problems. An empty list means the push may go ahead."""
    return path_problems(paths) + content_problems(added_text, metadata_text)
