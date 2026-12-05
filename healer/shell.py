"""Run external commands with a timeout and capture their output."""
import subprocess
from dataclasses import dataclass


@dataclass
class CmdResult:
    code: int
    output: str


def run(cmd, cwd=None, timeout=300, env=None) -> CmdResult:
    try:
        p = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env
        )
        return CmdResult(p.returncode, (p.stdout or "") + (p.stderr or ""))
    except subprocess.TimeoutExpired:
        return CmdResult(124, f"timed out after {timeout}s")
    except FileNotFoundError as exc:
        return CmdResult(127, f"command not found: {exc}")
