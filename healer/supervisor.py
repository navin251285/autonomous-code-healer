"""Run the app as a child process, check its health, and read its log."""
import os
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path


class AppProcess:
    def __init__(self, cmd, cwd, log_path, health_url, env=None, health_cmd=None):
        self.cmd = list(cmd)
        self.cwd = Path(cwd)
        self.log_path = Path(log_path)
        self.health_url = health_url
        self.health_cmd = list(health_cmd or [])
        self.env = dict(env or {})
        self.proc = None
        self.read_offset = 0
        self.start_offset = 0

    def start(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("ab") as log:
            self.proc = subprocess.Popen(
                self.cmd,
                cwd=self.cwd,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # own process group, so we can stop children too
                env={**os.environ, **self.env},
            )
        # Only log output written from now on is "new" for error detection.
        self.read_offset = self.log_path.stat().st_size
        self.start_offset = self.read_offset  # where this run of the app began in the log

    def stop(self, grace=5.0):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self._signal(signal.SIGTERM)
            try:
                self.proc.wait(grace)
            except subprocess.TimeoutExpired:
                self._signal(signal.SIGKILL)
                self.proc.wait()
        self.proc = None

    def _signal(self, sig):
        try:
            os.killpg(self.proc.pid, sig)
        except ProcessLookupError:
            pass

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def exit_status(self):
        """How the process ended: 'exit code N', 'killed by signal N', or 'still running'."""
        if self.proc is None or self.proc.poll() is None:
            return "still running"
        code = self.proc.returncode
        if code < 0:
            return f"killed by signal {-code}"
        return f"exit code {code}"

    def healthy(self):
        """Health by command (exit 0), by HTTP URL (200), or, with neither, by process status."""
        if self.health_cmd:
            try:
                r = subprocess.run(self.health_cmd, cwd=self.cwd, timeout=10, capture_output=True,
                                   env={**os.environ, **self.env})
                return r.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                return False
        if not self.health_url:
            return self.running()
        try:
            with urllib.request.urlopen(self.health_url, timeout=2) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def wait_healthy(self, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.running():
                return False
            if self.healthy():
                return True
            time.sleep(0.2)
        return False

    def restart(self, timeout):
        self.stop()
        self.start()
        return self.wait_healthy(timeout)

    def new_log_text(self):
        """Return log text written since the last call (or since start)."""
        if not self.log_path.exists():
            return ""
        with self.log_path.open("rb") as f:
            f.seek(self.read_offset)
            data = f.read()
        self.read_offset += len(data)
        return data.decode(errors="replace")

    def log_since_start(self):
        """Log text written by the current (or last) run of the app, not by earlier runs."""
        if not self.log_path.exists():
            return ""
        with self.log_path.open("rb") as f:
            f.seek(self.start_offset)
            return f.read().decode(errors="replace")

    def log_tail(self, lines=150):
        if not self.log_path.exists():
            return ""
        text = self.log_path.read_text(errors="replace").splitlines()
        return "\n".join(text[-lines:])
