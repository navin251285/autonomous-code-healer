"""Append-only event log, status file, and persistent agent state."""
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


def _atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


class Ledger:
    def __init__(self, state_dir):
        self.dir = Path(state_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.dir / "events.jsonl"
        self.status_path = self.dir / "status.json"
        self.state_path = self.dir / "state.json"

    def record(self, kind, **data):
        event = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "kind": kind,
            **data,
        }
        with self.events_path.open("a") as f:
            f.write(json.dumps(event, default=str) + "\n")
        return event

    def events(self, limit=None):
        if not self.events_path.exists():
            return []
        lines = self.events_path.read_text().splitlines()
        rows = [json.loads(line) for line in lines if line.strip()]
        return rows[-limit:] if limit else rows

    def load_state(self):
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {"good_sha": None, "seq": 0, "processed": [], "cooldown": {}, "baseline": {}}

    def save_state(self, state):
        _atomic_write(self.state_path, json.dumps(state, indent=2))

    def set_status(self, **fields):
        fields["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _atomic_write(self.status_path, json.dumps(fields, indent=2, default=str))

    def read_status(self):
        if self.status_path.exists():
            return json.loads(self.status_path.read_text())
        return {}


def now():
    return time.time()
