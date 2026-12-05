"""Target configuration: everything the healer needs to know about one app."""
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ALLOWED = ["*.py", "*.html", "*.js", "*.css", "*.md", "*.toml", "*.txt", "*.json"]
DEFAULT_DENIED = [
    ".env", ".env.*", "*/.env", "*/.env.*",
    "*.pem", "*.key", ".git/*", "*/.git/*",
    "test*", "*/test*", "tests/*", "*/tests/*", "conftest.py", "*/conftest.py",
]

REQUIRED = ["name", "repo", "state_dir", "start_cmd", "health_url", "test_cmd"]


@dataclass
class Target:
    name: str
    repo: Path
    state_dir: Path
    start_cmd: list
    health_url: str
    test_cmd: list
    error_patterns: list = field(default_factory=lambda: ["Traceback"])
    requirements_dir: Path | None = None
    copy_into_live: list = field(default_factory=list)
    env: dict = field(default_factory=dict)
    env_file: Path | None = None
    allowed_paths: list = field(default_factory=lambda: list(DEFAULT_ALLOWED))
    denied_paths: list = field(default_factory=lambda: list(DEFAULT_DENIED))
    max_files: int = 3
    max_lines: int = 200
    max_attempts: int = 3
    check_interval_s: float = 5.0
    failure_threshold: int = 3
    ready_timeout_s: float = 30.0
    verify_window_s: float = 5.0
    test_timeout_s: float = 300.0
    cooldown_s: float = 600.0
    model: str = "claude-sonnet-5-5"
    commit_author: str = "code-healer <healer@localhost>"
    dashboard_port: int = 8800


def load_target(path) -> Target:
    path = Path(path).resolve()  # relative paths inside the file are relative to this file
    data = tomllib.loads(path.read_text())
    missing = [k for k in REQUIRED if k not in data]
    if missing:
        raise ValueError(f"{path}: missing required keys: {', '.join(missing)}")

    base = path.parent

    def resolve(value):
        if value is None:
            return None
        p = Path(value)
        return p if p.is_absolute() else (base / p)

    t = Target(
        name=data["name"],
        repo=resolve(data["repo"]),
        state_dir=resolve(data["state_dir"]),
        start_cmd=list(data["start_cmd"]),
        health_url=data["health_url"],
        test_cmd=list(data["test_cmd"]),
    )
    optional = [
        "error_patterns", "copy_into_live", "env", "allowed_paths", "denied_paths",
        "max_files", "max_lines", "max_attempts", "check_interval_s", "failure_threshold",
        "ready_timeout_s", "verify_window_s", "test_timeout_s", "cooldown_s", "model",
        "commit_author", "dashboard_port",
    ]
    for key in optional:
        if key in data:
            setattr(t, key, data[key])
    if "requirements_dir" in data:
        t.requirements_dir = resolve(data["requirements_dir"])
    if "env_file" in data:
        t.env_file = resolve(data["env_file"])
    if t.max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    return t
