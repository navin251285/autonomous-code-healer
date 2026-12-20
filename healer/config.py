"""Target configuration: everything the healer needs to know about one app."""
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ALLOWED = [
    # web and scripting
    "*.py", "*.html", "*.js", "*.jsx", "*.ts", "*.tsx", "*.vue", "*.css", "*.scss", "*.rb", "*.php", "*.sh",
    # compiled languages and their module files
    "*.go", "*.mod", "*.java", "*.kt", "*.rs", "*.cs", "*.c", "*.h", "*.cc", "*.cpp", "*.hpp", "*.swift",
    # data, config and docs
    "*.md", "*.toml", "*.txt", "*.json", "*.yaml", "*.yml", "*.xml", "*.sql",
]
# Never sent to the model and never changed.
SECRET_GLOBS = [".env", ".env.*", "*/.env", "*/.env.*", "*.pem", "*.key", ".git/*", "*/.git/*"]
# Never changed, but sent to the model read-only, so a fix can match the expected behaviour.
TEST_GLOBS = ["test*", "*/test*", "tests/*", "*/tests/*", "conftest.py", "*/conftest.py"]
DEFAULT_DENIED = SECRET_GLOBS + TEST_GLOBS

# Failing-test patterns for common runners. The first capture group is the test id.
FORMAT_FAILURE_PATTERNS = {
    "pytest": r"^FAILED (\S+::\S+)",
    "jest": r"^\s*● (?!Console)(.+)$",
    "go": r"^\s*--- FAIL: (\S+)",
}

REQUIRED = ["name", "repo", "state_dir", "start_cmd", "test_cmd"]


@dataclass
class Target:
    name: str
    repo: Path
    state_dir: Path
    start_cmd: list
    test_cmd: list
    health_url: str | None = None  # HTTP health check; if unset, use health_cmd or process status
    health_cmd: list = field(default_factory=list)  # command; exit 0 means healthy
    # Crash-loop control: wait restart_backoff_s * 2^(n-1) seconds (max 300) after the nth crash,
    # and stop restarting after max_crashes crashes in a row. A healthy check resets the count.
    restart_backoff_s: float = 2.0
    # Glob patterns. A fix that touches a matching file is kept on its heal/ branch and not promoted.
    review_paths: list = field(default_factory=list)
    # Command run for each incident event; the event is sent as JSON on stdin.
    notify_cmd: list = field(default_factory=list)
    max_crashes: int = 5
    error_patterns: list = field(default_factory=lambda: ["Traceback"])
    # First capture group must be the failing test id. Default matches pytest's summary lines.
    failure_pattern: str = r"^FAILED (\S+::\S+)"
    setup_cmd: list = field(default_factory=list)  # e.g. ["npm", "install"], run before tests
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
    max_deploys_per_hour: int = 5      # promotions allowed per rolling hour
    max_model_calls_per_day: int = 50  # model calls allowed per UTC day
    # Failing tests the owner accepts as pre-existing. If set, the gate uses this list instead
    # of measuring the starting commit, so a healer started on a broken commit cannot
    # record its own breakage as the baseline.
    known_failures: list | None = None
    # Push every heal/ branch to origin as soon as it is committed (pass or fail).
    auto_push: bool = False
    # Paths the healer requests on every check, e.g. "/calc?a=3&b=4&op=mul". A 5xx or no answer opens an incident.
    probes: list = field(default_factory=list)
    # Seconds between runs of the test suite on the live commit. 0 turns it off.
    test_every_s: float = 300.0
    # File that counts model calls per UTC day. Shared by every target that names it, so the
    # daily limit applies to all runs. Default: ~/.local/state/code-healer/model_calls.json
    budget_file: str | None = None
    # Test runner output format: pytest, jest or go. Sets failure_pattern unless it is given.
    test_format: str = "pytest"
    # Extra environment variables for the test command, e.g. CGO_ENABLED=0 for Go.
    test_env: dict = field(default_factory=dict)
    # Use the most recent passing ancestor commit as the baseline, when the starting commit fails.
    auto_baseline: bool = True
    # Regex for a request line in the app's log, with named groups method, path and status. Used to
    # find the failing request and re-send it after a fix. Default: the common access-log format.
    # Example for JSON logs: "method":"(?P<method>\w+)","url":"(?P<path>[^"]+)","status":(?P<status>\d+)
    access_log_pattern: str | None = None
    # Send the target's test files to the model, read-only, so its fix matches what the tests expect.
    send_tests_to_model: bool = True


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
        health_url=data.get("health_url"),
        test_cmd=list(data["test_cmd"]),
    )
    optional = [
        "error_patterns", "failure_pattern", "setup_cmd", "copy_into_live", "env", "allowed_paths", "denied_paths",
        "max_files", "max_lines", "max_attempts", "check_interval_s", "failure_threshold",
        "ready_timeout_s", "verify_window_s", "test_timeout_s", "cooldown_s", "model",
        "commit_author", "dashboard_port", "max_deploys_per_hour", "max_model_calls_per_day",
        "known_failures", "auto_push", "probes", "test_every_s", "budget_file", "health_cmd", "restart_backoff_s", "max_crashes", "review_paths", "notify_cmd", "test_format", "auto_baseline", "test_env",
        "access_log_pattern", "send_tests_to_model",
    ]
    for key in optional:
        if key in data:
            setattr(t, key, data[key])
    if "requirements_dir" in data:
        t.requirements_dir = resolve(data["requirements_dir"])
    if "env_file" in data:
        t.env_file = resolve(data["env_file"])
    if t.test_format not in FORMAT_FAILURE_PATTERNS:
        raise ValueError(f"{path}: test_format must be one of {', '.join(FORMAT_FAILURE_PATTERNS)}")
    if "failure_pattern" not in data:
        t.failure_pattern = FORMAT_FAILURE_PATTERNS[t.test_format]
    if t.probes and not t.health_url:
        raise ValueError(f"{path}: probes need an HTTP health_url to build request URLs")
    if t.max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    if t.known_failures is not None and not (
        isinstance(t.known_failures, list) and all(isinstance(x, str) for x in t.known_failures)
    ):
        raise ValueError(f"{path}: known_failures must be a list of test ids")
    try:
        import re

        re.compile(t.failure_pattern)
        for p in t.error_patterns:
            re.compile(p)
    except re.error as exc:
        raise ValueError(f"{path}: invalid regular expression: {exc}") from exc
    if t.access_log_pattern is not None:
        from .evidence import access_pattern

        try:
            access_pattern(t.access_log_pattern)
        except (re.error, ValueError) as exc:
            raise ValueError(f"{path}: access_log_pattern: {exc}") from exc
    if t.state_dir.resolve().is_relative_to(t.repo.resolve()):
        raise ValueError(
            f"{path}: state_dir must be outside the repo ({t.repo}); "
            "the healer's worktrees and logs would end up inside your source tree"
        )
    return t
