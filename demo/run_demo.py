"""Live demo of the code healer on calc-poc.

Sequence:
  1. Create a demo branch in calc-poc with one fault in the /history route.
  2. Start calc-poc from that branch and start the healer with its dashboard.
  3. Send normal traffic to the app (calc, status, health).
  4. Send the request that triggers the fault (GET /history).
  5. Watch the healer detect, propose a fix, run the test gate, deploy, and resolve.
  6. Check the app again and stop everything. calc-poc is returned to main.

Run as the user that owns calc-poc (jupyter). Use --dry-run to print the plan only.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

REPO = Path("/home/jupyter/calc-poc")
HEALER = Path("/home/jupyter/code-healer")
PYTHON = "/opt/micromamba/bin/python"
STATE_ROOT = Path("/home/jupyter/state/demo")
BRANCH_PREFIX = "demo-live"  # each run gets its own branch: demo-live-<timestamp>
APP_PORT = 5000
DASH_PORT = 8801
MODEL_CAP_PER_DAY = 3
KNOWN_FAILURES = ["test_app.py::test_div_by_zero", "test_app.py::test_sub"]
FAULT_OLD = 'ledger.read()}), 200'
FAULT_NEW = 'ledger.read()["rows"]}), 200'

MONITORING = """
WHAT IS MONITORED AND HOW
  calc-poc app (port 5000)
    GET /health    healer's liveness check. The healer restarts the app if this fails.
    app.log        healer reads new lines for "Traceback" and "Exception on". Either one
                   opens an incident.
  Healer, during each fix
    test gate      runs `pytest -q` on the patched copy. A fix is rejected if it adds
                   a failing test that is not in known_failures.
    deploy check   after promotion, the app must answer /health and log no new errors
                   during the verify window. Otherwise the healer rolls back.
  Healer dashboard (port 8801)
    GET /          the live page (refreshes every few seconds)
    GET /api/status   current state: app running, healthy, paused, current sha
    GET /api/events   event log, newest 300 events: detected, proposed, gate_passed,
                      promoted, rollback, incident_resolved, model_usage (tokens)
  App endpoints the demo uses
    GET /calc?a=&b=&op=add|sub|mul|div   calculator (sub and div have known defects)
    GET /history   transaction history (the demo fault is here)
    GET /status    app version
    GET /config    dashboard refresh interval
  Git (calc-poc)
    heal/<incident>-a<attempt>   each fix, committed by the healer
    demo-live                    the branch with the demo fault
"""


def log(msg):
    print(f"{datetime.now().strftime('%H:%M:%S')}  {msg}", flush=True)


def git(*args, check=True):
    cmd = ["git", "-c", "safe.directory=*", *args]
    return subprocess.run(cmd, cwd=REPO, check=check, capture_output=True, text=True).stdout.strip()


def http(port, path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
            return r.status, r.read().decode()[:120]
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except OSError as exc:
        return None, str(exc)


def port_free(port):
    return http(port, "/")[0] is None


def prepare_branch(branch):
    if git("branch", "--list", branch, check=False):
        raise SystemExit(f"Branch {branch} already exists. Choose another name.")
    if git("status", "--porcelain", "--untracked-files=no", check=False):
        raise SystemExit("calc-poc has uncommitted changes. Commit or stash them first.")
    git("checkout", "-q", "-b", branch, "main")
    app = REPO / "app.py"
    text = app.read_text()
    if text.count(FAULT_OLD) != 1:
        raise SystemExit("app.py does not contain the expected /history line; aborting")
    app.write_text(text.replace(FAULT_OLD, FAULT_NEW))
    git("-c", "user.name=demo-runner", "-c", "user.email=demo@localhost",
        "commit", "-q", "-am", "Demo: introduce fault in history route")
    return git("rev-parse", "--short", "HEAD")


def write_target(state_dir):
    state_dir.mkdir(parents=True, exist_ok=True)
    target = state_dir / "demo.toml"
    target.write_text(f'''name = "calc-poc"
repo = "{REPO}"
state_dir = "{state_dir}"
start_cmd = ["{PYTHON}", "app.py"]
health_url = "http://127.0.0.1:{APP_PORT}/health"
test_cmd = ["{PYTHON}", "-m", "pytest", "-q"]
error_patterns = ["Traceback", "Exception on"]
copy_into_live = [".env"]
env_file = "{REPO}/.env"
model = "claude-sonnet-5-5"
dashboard_port = {DASH_PORT}
max_model_calls_per_day = {MODEL_CAP_PER_DAY}
max_deploys_per_hour = 3
known_failures = {json.dumps(KNOWN_FAILURES)}
auto_push = true

[env]
APP_PORT = "{APP_PORT}"
''')
    return target


def start_healer(target, state_dir):
    out = open(state_dir / "healer.log", "w")
    return subprocess.Popen([PYTHON, "-m", "healer", "run", str(target)], cwd=HEALER,
                            stdout=out, stderr=subprocess.STDOUT, start_new_session=True)


def wait_healthy(timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if http(APP_PORT, "/health")[0] == 200:
            return True
        time.sleep(1)
    return False


def tail_events(path, seen):
    if not path.exists():
        return
    lines = path.read_text().splitlines()
    for line in lines[seen:]:
        ev = json.loads(line)
        kind = ev.get("kind")
        detail = {k: v for k, v in ev.items() if k not in ("ts", "kind")}
        log(f"healer  {kind:<18} {json.dumps(detail)[:150]}")
    return len(lines)


def stop(proc):
    if proc and proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=15)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the plan and monitoring map; change nothing")
    ap.add_argument("--traffic-seconds", type=int, default=30, help="normal traffic before the fault")
    ap.add_argument("--max-wait", type=int, default=240, help="seconds to wait for the healer")
    args = ap.parse_args()

    print(MONITORING)
    if args.dry_run:
        print("DRY RUN: nothing was changed. Steps: create branch, start app and healer,")
        print(f"send normal traffic for {args.traffic_seconds}s, send GET /history, watch, verify, stop.")
        return 0

    if not (port_free(APP_PORT) and port_free(DASH_PORT)):
        raise SystemExit(f"Ports {APP_PORT} and {DASH_PORT} must be free. Stop the processes using them.")
    if http(APP_PORT, "/health")[0] is None and not os.path.exists(REPO / ".env"):
        raise SystemExit("calc-poc/.env is missing.")

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    state_dir = STATE_ROOT / ts
    events = state_dir / "events.jsonl"
    healer = None
    try:
        branch = f"{BRANCH_PREFIX}-{ts}"
        log(f"creating branch {branch} with the fault")
        sha = prepare_branch(branch)
        log(f"branch {branch} at {sha}")
        target = write_target(state_dir)
        healer = start_healer(target, state_dir)
        log(f"healer started (pid {healer.pid}). Dashboard: http://127.0.0.1:{DASH_PORT}/")
        if not wait_healthy():
            raise SystemExit("app did not become healthy; see " + str(state_dir / "healer.log"))
        log(f"app healthy at http://127.0.0.1:{APP_PORT}/")

        log(f"normal traffic for {args.traffic_seconds}s")
        end = time.time() + args.traffic_seconds
        ops = ["add", "mul", "sub"]
        i = 0
        while time.time() < end:
            for path in ("/health", "/status", "/config",
                         f"/calc?a={i}&b=2&op={ops[i % 3]}"):
                code, _ = http(APP_PORT, path)
                log(f"app     GET {path:<28} -> {code}")
            i += 1
            time.sleep(2)

        log("sending the input that triggers the fault: GET /history")
        code, _ = http(APP_PORT, "/history")
        log(f"app     GET /history -> {code}")

        seen = 0
        deadline = time.time() + args.max_wait
        done = False
        while time.time() < deadline and not done:
            seen = tail_events(events, seen) or seen
            done = any(json.loads(l).get("kind") in ("incident_resolved", "incident_escalated")
                       for l in events.read_text().splitlines()) if events.exists() else False
            time.sleep(2)

        code, _ = http(APP_PORT, "/history")
        log(f"verify  GET /history -> {code} (expected 200 after a successful fix)")
        log(f"dashboard: http://127.0.0.1:{DASH_PORT}/   API: /api/status, /api/events")
        return 0 if code == 200 else 1
    finally:
        stop(healer)
        for pid in subprocess.run(["pgrep", "-f", "app.py"], capture_output=True, text=True).stdout.split():
            try:
                if os.readlink(f"/proc/{pid}/cwd").startswith(str(STATE_ROOT)):
                    os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass
        git("checkout", "-q", "main", check=False)
        log("stopped healer and app; calc-poc is back on main")


if __name__ == "__main__":
    sys.exit(main())
