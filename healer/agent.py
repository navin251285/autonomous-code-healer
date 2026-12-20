"""The healing loop: detect, propose, verify, promote or roll back, and record everything."""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
from fnmatch import fnmatch
from datetime import datetime, timezone
from pathlib import Path

from urllib.parse import urljoin

from .evidence import access_pattern, first_failing_request, last_failing_request, last_traceback, replayable_path
from .probes import fetch, probe_failed
from .config import SECRET_GLOBS, TEST_GLOBS
from .events import Ledger
from .policy import Policy, changed_files
from .repo import GitError, Repo
from .shell import run
from .supervisor import AppProcess

DEFAULT_BUDGET_FILE = Path.home() / ".local/state/code-healer/model_calls.json"
AUTO_BASELINE_DEPTH = 10
CONTEXT_BUDGET = 60_000  # characters of source sent to the model per attempt
FILE_LIMIT = 40_000
SUITE_ID = "<suite>"  # used when the runner fails but prints no per-test failures


class HeldForReview(RuntimeError):
    """A passing fix touched a review path; it stays on its heal/ branch."""


class SetupError(RuntimeError):
    pass


def run_tests(target, wt):
    """Return (failing test ids, finished, output). Works with any test runner.

    Failing ids come from `failure_pattern` (first capture group). If the runner fails but
    prints no ids, the whole suite counts as one failing id, so the gate still works from the
    exit code alone.
    """
    env = {**os.environ, **target.test_env} if target.test_env else None
    r = run(target.test_cmd, cwd=wt, timeout=target.test_timeout_s, env=env)
    pattern = re.compile(target.failure_pattern, re.M)
    failed = {m.group(1).strip() for m in pattern.finditer(r.output)}
    if r.code != 0 and not failed:
        failed = {SUITE_ID}
    finished = r.code not in (124, 127)  # timeout or command not found
    return failed, finished, r.output



def commit_message(kind, iid, attempt, summary):
    """Short subject for a healed commit; the evidence goes in the body without its log timestamp."""
    evidence = re.sub(r"^error in application log: \[[^\]]*\] ", "", summary).strip()
    subject = f"Repair {kind} incident {iid} (attempt {attempt})"
    body = f"Evidence: {evidence[:300]}\n\nThe change passed the test gate before deployment."
    return f"{subject}\n\n{body}"


class Healer:
    def __init__(self, target, proposer):
        self.t = target
        self.proposer = proposer
        self.ledger = Ledger(target.state_dir)
        self.repo = Repo(target.repo, target.commit_author)
        self.policy = Policy(target.allowed_paths, target.denied_paths, target.max_files, target.max_lines)
        self.live = target.state_dir / "live"
        self.worktrees = target.state_dir / "worktrees"
        self.scratch = target.state_dir / "scratch"
        self.app = AppProcess(
            target.start_cmd, self.live, target.state_dir / "logs" / "app.log",
            target.health_url, target.env, health_cmd=target.health_cmd,
        )
        self.access = access_pattern(target.access_log_pattern)  # how request lines look in the log
        self.pause_file = target.state_dir / "PAUSE"
        self.state = self.ledger.load_state()
        self.state.setdefault("deploys", [])       # timestamps of promotions
        self.fail_count = 0
        self._last_test_run = 0.0
        self.crash_streak = 0          # consecutive crashes since the last healthy check
        self.next_restart_at = 0.0     # no restart before this time
        self.crash_loop_reported = False

    # ---- lifecycle -------------------------------------------------------

    def start(self):
        for d in (self.worktrees, self.scratch):
            d.mkdir(parents=True, exist_ok=True)
        if not self.state.get("good_sha"):
            self.state["good_sha"] = self.repo.head()
        self.repo.ensure_live(self.live, self.state["good_sha"])
        for name in self.t.copy_into_live:  # untracked runtime files, e.g. .env
            src = self.t.repo / name
            if src.exists():
                shutil.copy2(src, self.live / name)
        try:
            self._setup(self.live)
        except SetupError as exc:
            self.ledger.record("setup_failed", where="live", reason=str(exc)[:500])
        self.app.start()
        ok = self.app.wait_healthy(self.t.ready_timeout_s)
        self.ledger.record("started", healthy=ok, sha=self.state["good_sha"])
        if not ok:
            self._incident("crash", "app did not become healthy after start", self.app.log_tail())
        self._save()

    def stop(self):
        self.app.stop()
        self.ledger.record("stopped")

    def run_forever(self):
        """Run until interrupted. SIGTERM is treated like Ctrl+C, so the app is always stopped."""
        def _interrupt(signum, frame):
            raise KeyboardInterrupt
        previous = signal.signal(signal.SIGTERM, _interrupt)
        self.start()
        try:
            while True:
                self.tick()
                time.sleep(self.t.check_interval_s)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
            signal.signal(signal.SIGTERM, previous)

    # ---- detection -------------------------------------------------------

    def paused(self):
        """Kill switch: while the PAUSE file exists, the healer only observes."""
        return self.pause_file.exists()

    def tick(self):
        if self.paused():
            self.ledger.set_status(paused=True, open_incident=None, **self._snapshot())
            return
        if not self.app.running():
            self.fail_count = 0
            if not self._may_restart():
                self.ledger.set_status(open_incident=None, **self._snapshot())
                self._save()
                return
            status = self.app.exit_status()
            # Only this run's output: a traceback from before the last restart is not this crash.
            tb = last_traceback(self.app.log_since_start())
            if status.startswith("killed by signal") and not tb:
                self._restart_after_kill(status)
                self._save()
                self.ledger.set_status(open_incident=None, **self._snapshot())
                return
            last_line = tb.splitlines()[-1] if tb else ""
            sig = hashlib.sha1(f"crash|{status}|{last_line}".encode()).hexdigest()[:12]
            self._incident("crash", f"the application process exited ({status})", tb or self.app.log_tail(), sig=sig)
        elif self.app.healthy():
            self.fail_count = 0
            self.crash_streak = 0
            self.crash_loop_reported = False
            self._scan_for_errors()
            self._run_probes()
            self._run_scheduled_tests()
        else:
            self.fail_count += 1
            if self.fail_count >= self.t.failure_threshold:
                self.fail_count = 0
                self._incident("unhealthy", f"health check failed {self.t.failure_threshold} times", self.app.log_tail())
        self._check_requirements()
        self._save()
        self.ledger.set_status(open_incident=None, **self._snapshot())

    def _may_restart(self):
        """Count this crash and decide whether the app may be restarted now."""
        now = time.time()
        if self.crash_streak >= self.t.max_crashes:
            if not self.crash_loop_reported:
                self.crash_loop_reported = True
                self.ledger.record("crash_loop", crashes=self.crash_streak,
                                   reason="stopped restarting; restart the healer to try again")
            return False
        if now < self.next_restart_at:
            return False  # still backing off; this crash was already counted
        self.crash_streak += 1
        self.next_restart_at = now + min(self.t.restart_backoff_s * 2 ** (self.crash_streak - 1), 300.0)
        return True

    def _run_scheduled_tests(self):
        """Run the suite on the live commit. Only failures not in the baseline open an incident."""
        if self.t.test_every_s <= 0 or time.time() - self._last_test_run < self.t.test_every_s:
            return
        self._last_test_run = time.time()
        try:
            baseline = self._baseline(self.live, self.state["good_sha"])
        except SetupError as exc:
            self.ledger.record("test_run_failed", reason=str(exc)[:300])
            return
        failed, finished, output = self._run_tests(self.live)
        if not finished:
            self.ledger.record("test_run_failed", reason="test command did not finish")
            return
        new = sorted(failed - baseline)
        self.ledger.record("test_run", failed=sorted(failed), new_failures=new)
        if new:
            sig = hashlib.sha1("|".join(new).encode()).hexdigest()[:12]
            self._incident("tests", f"new test failures: {', '.join(new)[:160]}", output[-3000:], sig=sig)

    def _run_probes(self):
        if not self.t.health_url:
            return  # probes need an HTTP URL
        for path in self.t.probes:
            status, body = fetch(urljoin(self.t.health_url, path))
            if probe_failed(status):
                tb = last_traceback(self.app.log_tail(400))
                evidence = f"GET {path} -> {status}\n{body}\n\n" + (tb or self.app.log_tail(400))
                sig = hashlib.sha1(f"{path}|{status}".encode()).hexdigest()[:12]
                shown = status if status is not None else "no response"
                self._incident("probe", f"GET {path} returned {shown}", evidence, sig=sig, replay=path)
                return

    def _scan_for_errors(self):
        text = self.app.new_log_text()
        if not text:
            return
        patterns = [re.compile(p) for p in self.t.error_patterns]
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if any(p.search(line) for p in patterns):
                sig = hashlib.sha1(line.encode()).hexdigest()[:12]
                excerpt = "\n".join(lines[i:i + 80])
                parts = []
                # The request that hit this error is logged right after it; other 5xx lines in the
                # same chunk may belong to other requests (e.g. a gateway's 502 for another service).
                request = (first_failing_request("\n".join(lines[i:]), self.access)
                           or last_failing_request(text, self.access))
                if request:
                    parts.append("Failing request (from the log): " + request)
                replay = replayable_path(request, self.access)
                tb = last_traceback(text)
                if tb:
                    parts.append(tb)
                parts.append(excerpt)
                self._incident("error", f"error in application log: {line.strip()[:160]}", "\n\n".join(parts),
                               sig=sig, replay=replay)
                return

    def _check_requirements(self):
        d = self.t.requirements_dir
        if not d or not d.exists():
            return
        for f in sorted(d.glob("*.md")):
            content = f.read_text()
            key = f"{f.name}:{hashlib.sha1(content.encode()).hexdigest()[:12]}"
            if key in self.state["processed"]:
                continue
            self.state["processed"].append(key)
            self._save()
            self._incident("requirement", f"new requirement: {f.name}", content)

    # ---- healing ---------------------------------------------------------

    def _incident(self, kind, summary, evidence, sig=None, replay=None):
        """Open an incident and try to fix it. `replay` is a GET path that failed; it is re-sent after deploy."""
        self.ledger.record("detected", incident_kind=kind, summary=summary)
        if sig and self._cooling_down(sig):
            self.ledger.record("skipped", incident_kind=kind, reason="cooldown", signature=sig)
            if not self.app.running():
                self._ensure_up()  # a skipped crash must still leave the app running
            return False
        self.state["seq"] += 1
        iid = f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{self.state['seq']:03d}"
        self.ledger.record("incident_opened", incident=iid, incident_kind=kind, summary=summary)
        self._notify("incident_opened", incident=iid, incident_kind=kind, summary=summary)
        self.ledger.set_status(open_incident=iid, summary=summary, **self._snapshot())
        blocked = self._limit_reason()
        if blocked:
            self.ledger.record("incident_escalated", incident=iid, attempts=0, last_feedback=blocked)
            self._notify("incident_escalated", incident=iid, reason=blocked)
            if sig:
                self.state["cooldown"][sig] = time.time() + self.t.cooldown_s
            self._ensure_up()
            self.ledger.set_status(open_incident=None, escalated=iid, **self._snapshot())
            return False
        feedback = None
        for attempt in range(1, self.t.max_attempts + 1):
            try:
                ok, feedback = self._attempt(iid, attempt, kind, summary, evidence, feedback, replay)
            except HeldForReview as held:
                self.ledger.record("incident_escalated", incident=iid, attempts=attempt, reason="held for review", files=str(held))
                self._notify("incident_held", incident=iid, files=str(held))
                if sig:
                    self.state["cooldown"][sig] = time.time() + self.t.cooldown_s
                self._ensure_up()
                self.ledger.set_status(open_incident=None, escalated=iid, **self._snapshot())
                return False
            if ok:
                self.ledger.record("incident_resolved", incident=iid, attempts=attempt, sha=self.state["good_sha"])
                self._notify("incident_resolved", incident=iid, attempts=attempt)
                self._ensure_up()
                self.ledger.set_status(open_incident=None, **self._snapshot())
                return True
        self.ledger.record("incident_escalated", incident=iid, attempts=self.t.max_attempts, last_feedback=(feedback or "")[-600:])
        self._notify("incident_escalated", incident=iid, attempts=self.t.max_attempts)
        if sig:
            self.state["cooldown"][sig] = time.time() + self.t.cooldown_s
        self._ensure_up()
        self.ledger.set_status(open_incident=None, escalated=iid, **self._snapshot())
        return False

    def _attempt(self, iid, attempt, kind, summary, evidence, feedback, replay=None):
        """One candidate fix. Returns (promoted, feedback_for_next_attempt)."""
        branch = f"heal/{iid}-a{attempt}"
        wt = self.worktrees / f"{iid}-a{attempt}"
        base = self.state["good_sha"]
        blocked = self._limit_reason()
        if blocked:  # checked before every attempt, not only when an incident opens
            return False, blocked
        diff = None
        try:
            self.repo.add_worktree(wt, branch, base)
            self._setup(wt)
            files, tests = self._context_files(wt, evidence)
            self._count_model_call()
            diff = self.proposer.propose(self._task(kind, summary), evidence, files, feedback, tests=tests)
            usage = getattr(self.proposer, "last_usage", None)
            if usage:
                self.ledger.record("model_usage", incident=iid, attempt=attempt, **usage)
            touched = changed_files(diff)
            self.ledger.record("proposed", incident=iid, attempt=attempt, files=touched)

            violations = self.policy.check(diff)
            if violations:
                reason = "policy rejected: " + "; ".join(violations)
                self.ledger.record("rejected", incident=iid, attempt=attempt, reason=reason)
                return False, reason

            baseline = self._baseline(wt, base)
            sha = self.repo.commit_diff(wt, diff, commit_message(kind, iid, attempt, summary), touched, self.scratch)
            self._push(iid, attempt, branch)

            failed, finished, output = self._run_tests(wt)
            new_failures = sorted(failed - baseline)
            if not finished or new_failures:
                reason = (
                    "tests did not finish (timeout or missing command)" if not finished
                    else "new test failures: " + ", ".join(new_failures)
                )
                self.ledger.record("gate_failed", incident=iid, attempt=attempt, reason=reason, sha=sha)
                return False, f"{reason}\n{output[-3000:]}"
            self.ledger.record("gate_passed", incident=iid, attempt=attempt, sha=sha, baseline_failures=sorted(baseline))
            held = [f for f in touched if any(fnmatch(f, pat) for pat in self.t.review_paths)]
            if held:
                self.ledger.record("review_required", incident=iid, attempt=attempt, sha=sha, files=held)
                raise HeldForReview(", ".join(held))
            return self._promote(iid, attempt, sha, base, replay)
        except HeldForReview:
            raise
        except Exception as exc:  # the agent must survive a bad model reply or a git error
            reason = f"{type(exc).__name__}: {exc}"
            self.ledger.record("attempt_error", incident=iid, attempt=attempt, reason=reason[:500],
                               diff_head=(diff or "")[:1500])
            return False, reason
        finally:
            self.repo.drop_worktree(wt)

    def _push(self, iid, attempt, branch):
        """Publish the attempt's branch. A failed push is recorded and does not stop healing."""
        if not self.t.auto_push:
            return
        ok, detail = self.repo.push_branch(branch)
        self.ledger.record("pushed" if ok else "push_failed", incident=iid, attempt=attempt, branch=branch, detail=detail)

    def _promote(self, iid, attempt, sha, previous, replay=None):
        """Deploy `sha` to live, restart, and keep it only if the app is healthy and the bug is gone."""
        self.repo.checkout(self.live, sha)
        if self.app.restart(self.t.ready_timeout_s):
            time.sleep(self.t.verify_window_s)
            errors = self._new_errors() or self._replay_failure(iid, attempt, replay)
            if not errors:
                self.state["good_sha"] = sha
                self.state["deploys"] = (self.state["deploys"] + [time.time()])[-100:]
                self._save()
                self.ledger.record("promoted", incident=iid, attempt=attempt, sha=sha, previous=previous)
                return True, ""
            reason = "after deploy: " + errors
        else:
            reason = "app not healthy after deploy"
        self.repo.checkout(self.live, previous)
        self.app.restart(self.t.ready_timeout_s)
        self.ledger.record("rollback", incident=iid, attempt=attempt, sha=sha, restored=previous, reason=reason)
        return False, reason

    def _replay_failure(self, iid, attempt, replay):
        """Re-send the request that failed in production. Return why it still fails, or ''."""
        if not replay or not self.t.health_url:
            return ""
        status, body = fetch(urljoin(self.t.health_url, replay))
        errors = self._new_errors()  # the request may log a traceback even if it answers
        ok = not probe_failed(status) and not errors
        self.ledger.record("replayed", incident=iid, attempt=attempt, request=f"GET {replay}",
                           status=status, ok=ok)
        if ok:
            return ""
        shown = status if status is not None else "no response"
        detail = f"the failing request still fails: GET {replay} returned {shown}"
        if errors:
            detail += f"; log: {errors}"
        return f"{detail}\n{body[:500]}"

    def _restart_after_kill(self, status):
        """The process was killed from outside (no traceback): restart it, do not change code."""
        self.ledger.record("detected", incident_kind="crash", summary=f"the application process was {status}")
        self.ledger.record("restarted", reason=f"{status} with no traceback; restarted without a code change",
                           sha=self.state["good_sha"])
        self._notify("app_restarted", reason=status)
        self._ensure_up()

    def _ensure_up(self):
        if self.app.running() and self.app.healthy():
            return
        self.repo.checkout(self.live, self.state["good_sha"])
        if not self.app.restart(self.t.ready_timeout_s):
            self.ledger.record("app_down", sha=self.state["good_sha"], message="could not restore the last good version")

    def _new_errors(self):
        text = self.app.new_log_text()
        patterns = [re.compile(p) for p in self.t.error_patterns]
        for line in text.splitlines():
            if any(p.search(line) for p in patterns):
                return line.strip()[:160]
        return ""

    # ---- tests -----------------------------------------------------------

    def _run_tests(self, wt):
        return run_tests(self.t, wt)

    def _setup(self, path):
        if not self.t.setup_cmd:
            return
        r = run(self.t.setup_cmd, cwd=path, timeout=self.t.test_timeout_s)
        if r.code != 0:
            raise SetupError(f"setup command failed: {r.output[-500:]}")

    def _baseline(self, wt, sha):
        """Failing tests before any change. Cached per commit, or the owner's list if one is set."""
        if self.t.known_failures is not None:
            return set(self.t.known_failures)
        cached = self.state["baseline"].get(sha)
        if cached is not None:
            return set(cached)
        failed, finished, _ = self._run_tests(wt)
        if not finished:
            raise SetupError("baseline test run did not finish; check test_cmd")
        if failed and self.t.auto_baseline:
            try:
                green = self._last_green_ancestor(sha)
            except GitError:
                green = None  # no usable history: keep the measured baseline
            if green:
                self.ledger.record("baseline_from", sha=sha, green=green)
                failed = set()  # the most recent passing commit has no failing tests
        self.state["baseline"][sha] = sorted(failed)
        return failed

    def _last_green_ancestor(self, sha):
        """Newest first-parent ancestor (up to AUTO_BASELINE_DEPTH) whose suite passes, or None."""
        revs = self.repo._git("rev-list", "--first-parent", "-n", str(AUTO_BASELINE_DEPTH + 1), sha).split()[1:]
        for rev in revs:
            tmp = self.scratch / f"baseline-{rev[:12]}"
            self.repo.detached_worktree(tmp, rev)
            try:
                failed, finished, _ = self._run_tests(tmp)
                if finished and not failed:
                    return rev
            finally:
                self.repo.drop_worktree(tmp)
        return None

    # ---- context and wording --------------------------------------------

    def _is_readonly_test(self, rel):
        """A test file in this target's scope: shown to the model, never changed by it."""
        return (self.t.send_tests_to_model
                and any(fnmatch(rel, pat) for pat in TEST_GLOBS)
                and not any(fnmatch(rel, pat) for pat in SECRET_GLOBS)
                and any(fnmatch(rel, pat) for pat in self.t.allowed_paths))

    def _context_files(self, wt, evidence):
        """Return (editable files, read-only test files) to send to the model, within the budget."""
        candidates = []
        for p in sorted(Path(wt).rglob("*")):
            if not p.is_file() or ".git" in p.parts:
                continue
            rel = p.relative_to(wt).as_posix()
            editable = self.policy.path_ok(rel)
            if not editable and not self._is_readonly_test(rel):
                continue
            if p.stat().st_size > FILE_LIMIT:
                continue
            candidates.append((rel, p, editable))
        # Files named in the traceback or evidence come first, then tests, then the rest,
        # so the most useful files survive the budget.
        def priority(c):
            named = c[0] in evidence or Path(c[0]).name in evidence
            return (not named, c[2], c[0])
        candidates.sort(key=priority)
        files, tests, used = {}, {}, 0
        for rel, p, editable in candidates:
            text = p.read_text(errors="replace")
            if used + len(text) > CONTEXT_BUDGET:
                continue
            (files if editable else tests)[rel] = text
            used += len(text)
        return files, tests

    def _task(self, kind, summary):
        if kind == "requirement":
            return (
                f"Implement this new requirement in the application ({summary}). "
                "Existing tests must keep passing. Do not modify tests."
            )
        return (
            f"Fix the defect that caused this production problem: {summary}. "
            "Make the smallest change that stops it. Do not modify tests."
        )

    def _notify(self, event, **fields):
        """Send an incident event to notify_cmd. Failures are recorded and never stop healing."""
        if not self.t.notify_cmd:
            return
        payload = json.dumps({"event": event, "target": self.t.name, **fields})
        try:
            r = subprocess.run(self.t.notify_cmd, input=payload, text=True, capture_output=True, timeout=15)
            if r.returncode != 0:
                self.ledger.record("notify_failed", event=event, reason=r.stderr.strip()[-200:])
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.ledger.record("notify_failed", event=event, reason=str(exc)[:200])

    def _budget_path(self):
        return Path(self.t.budget_file) if self.t.budget_file else DEFAULT_BUDGET_FILE

    def _calls_today(self):
        today = datetime.now(timezone.utc).date().isoformat()
        try:
            counts = json.loads(self._budget_path().read_text())
        except (OSError, ValueError):
            counts = {}
        return int(counts.get(today, 0))

    def _count_model_call(self):
        today = datetime.now(timezone.utc).date().isoformat()
        path = self._budget_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            counts = json.loads(path.read_text())
        except (OSError, ValueError):
            counts = {}
        counts[today] = int(counts.get(today, 0)) + 1
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(counts))
        tmp.replace(path)
        self._save()

    def _limit_reason(self):
        """Return why new healing is blocked, or '' if it may proceed."""
        now = time.time()
        recent = [t for t in self.state["deploys"] if now - t < 3600]
        if len(recent) >= self.t.max_deploys_per_hour:
            return f"deploy limit reached: {len(recent)} in the last hour (max {self.t.max_deploys_per_hour})"
        used = self._calls_today()
        if used >= self.t.max_model_calls_per_day:
            return f"daily model budget reached: {used} calls today (max {self.t.max_model_calls_per_day})"
        return ""

    def _cooling_down(self, sig):
        until = self.state["cooldown"].get(sig, 0)
        return time.time() < until

    def _snapshot(self):
        return {
            "app": "up" if (self.app.running() and self.app.healthy()) else "down",
            "good_sha": self.state.get("good_sha"),
            "target": self.t.name,
        }

    def _save(self):
        self.ledger.save_state(self.state)
