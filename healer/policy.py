"""Decide whether a proposed diff may be applied. Rules are checked before any code runs."""
import re
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import PurePosixPath


def changed_files(diff):
    files = set()
    for m in re.finditer(r"^(?:\+\+\+|---) [ab]/(.+?)\s*$", diff, re.M):
        files.add(m.group(1))
    return sorted(files)


def changed_lines(diff):
    n = 0
    for line in diff.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line[:1] in ("+", "-"):
            n += 1
    return n


@dataclass
class Policy:
    allowed: list
    denied: list
    max_files: int
    max_lines: int

    def path_ok(self, rel):
        p = PurePosixPath(rel)
        if p.is_absolute() or ".." in p.parts:
            return False
        if any(fnmatch(rel, pat) for pat in self.denied):
            return False
        return any(fnmatch(rel, pat) for pat in self.allowed)

    def check(self, diff):
        """Return a list of violations. Empty list means the diff is allowed."""
        violations = []
        files = changed_files(diff)
        if not files:
            violations.append("diff changes no files")
        if len(files) > self.max_files:
            violations.append(f"too many files: {len(files)} > {self.max_files}")
        for f in files:
            if not self.path_ok(f):
                violations.append(f"path not allowed: {f}")
        lines = changed_lines(diff)
        if lines > self.max_lines:
            violations.append(f"too many changed lines: {lines} > {self.max_lines}")
        return violations
