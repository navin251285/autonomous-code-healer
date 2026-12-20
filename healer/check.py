"""Pre-flight check for a target. Runs the same steps the healer will rely on, in a throwaway worktree."""
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from .agent import SUITE_ID, SetupError, run_tests
from .repo import GitError, Repo
from .shell import run
from .supervisor import AppProcess


def check_target(target, require_key=True):
    """Return a list of (name, ok, detail). Never changes the user's repo."""
    results = []

    def add(name, ok, detail=""):
        results.append((name, bool(ok), detail))
        return ok

    repo = Repo(target.repo, target.commit_author)
    try:
        repo.head()
    except GitError as exc:
        add("git repository", False, f"{target.repo} is not a git repo with a commit ({exc})")
        return results
    add("git repository", True, str(target.repo))

    status = run(["git", "status", "--porcelain"], cwd=target.repo).output.strip()
    # Informational only: the healer always works from the last commit.
    add("working tree", True, "clean" if not status else "has uncommitted changes (ignored; healer uses the last commit)")

    for label, cmd in (("start command", target.start_cmd), ("test command", target.test_cmd)):
        found = shutil.which(cmd[0]) is not None
        add(label, found, cmd[0] if found else f"'{cmd[0]}' not found on PATH")

    if target.env_file:
        add("env file", target.env_file.exists(), str(target.env_file))
    if require_key:
        key_ok = bool(os.environ.get("ANTHROPIC_API_KEY"))
        add("model key", key_ok, "set" if key_ok else "ANTHROPIC_API_KEY is not set (load env_file or export it)")

    if target.requirements_dir is not None:
        add("requirements folder", target.requirements_dir.exists(), str(target.requirements_dir))

    # Dry run in a throwaway worktree: setup, baseline tests, start, health.
    check_root = target.state_dir / "check" / datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    wt = check_root / "worktree"
    app = None
    try:
        check_root.mkdir(parents=True, exist_ok=True)
        head = repo.head()
        repo.detached_worktree(wt, head)  # no branch, so a check leaves nothing in the repo
        add("checkout at HEAD", True, head[:12])

        if target.setup_cmd:
            r = run(target.setup_cmd, cwd=wt, timeout=target.test_timeout_s)
            add("setup command", r.code == 0, "ok" if r.code == 0 else r.output[-300:])
            if r.code != 0:
                return results

        failed, finished, output = run_tests(target, wt)
        add("test command finishes", finished, "" if finished else output[-300:])
        if finished:
            detail = f"{len(failed - {SUITE_ID})} failing test(s) already at HEAD (baseline)"
            if SUITE_ID in failed:
                detail = "suite fails at HEAD and prints no per-test ids"
            add("baseline tests", True, detail)
            if failed:
                names = ", ".join(sorted(failed))
                add("baseline failures listed", True, names[:300])
            if target.known_failures is not None and SUITE_ID not in failed:
                unlisted = sorted(failed - set(target.known_failures))
                add(
                    "known failures cover HEAD",
                    not unlisted,
                    "all failing tests are in known_failures" if not unlisted
                    else "not in known_failures: " + ", ".join(unlisted)[:300],
                )

        if target.health_url:
            port_free = not AppProcess(target.start_cmd, wt, check_root / "app.log", target.health_url).healthy()
            add("health port free", port_free, target.health_url if port_free else "something already answers at the health URL")
        else:
            port_free = True
            add("health check", True, "by command" if target.health_cmd else "by process status (no HTTP URL)")
        if port_free:
            app = AppProcess(target.start_cmd, wt, check_root / "app.log", target.health_url, target.env,
                             health_cmd=target.health_cmd)
            app.start()
            healthy = app.wait_healthy(target.ready_timeout_s)
            if healthy:
                detail = "ok"
            elif not app.running():
                detail = "process exited: " + app.log_tail(30)[-300:]
            else:
                detail = ("process is running but the health URL did not answer; "
                          "check that [env] sets the port the health_url uses")
            add("app starts and reports healthy", healthy, detail)
    except (GitError, SetupError) as exc:
        add("dry run", False, str(exc)[:400])
    finally:
        if app is not None:
            app.stop()
        try:
            repo.drop_worktree(wt)
        except GitError:
            pass
        shutil.rmtree(check_root, ignore_errors=True)
    return results


def print_report(results):
    width = max(len(n) for n, _, _ in results) if results else 10
    for name, ok, detail in results:
        mark = "OK  " if ok else "FAIL"
        print(f"  {mark} {name:<{width}}  {detail}")
    return all(ok for _, ok, _ in results)
