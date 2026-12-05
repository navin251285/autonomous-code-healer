"""The healing loop: detect, propose, verify, promote or roll back, and record everything."""
import hashlib
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from .events import Ledger
from .policy import Policy, changed_files
from .repo import Repo
from .shell import run
from .supervisor import AppProcess

CONTEXT_BUDGET = 60_000  # characters of source sent to the model per attempt
FILE_LIMIT = 40_000
TEST_SUMMARY = re.compile(r"\d+ (passed|failed|error)|no tests ran")
FAILED_LINE = re.compile(r"^FAILED (\S+)", re.M)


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
            target.health_url, target.env,
        )
        self.state = self.ledger.load_state()
        self.fail_count = 0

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
        self.start()
        try:
            while True:
                self.tick()
                time.sleep(self.t.check_interval_s)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    # ---- detection -------------------------------------------------------

    def tick(self):
        if not self.app.running():
            self.fail_count = 0
            self._incident("crash", "the application process exited", self.app.log_tail())
        elif self.app.healthy():
            self.fail_count = 0
            self._scan_for_errors()
        else:
            self.fail_count += 1
            if self.fail_count >= self.t.failure_threshold:
                self.fail_count = 0
                self._incident("unhealthy", f"health check failed {self.t.failure_threshold} times", self.app.log_tail())
        self._check_requirements()
        self._save()
        self.ledger.set_status(open_incident=None, **self._snapshot())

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
                self._incident("error", f"error in application log: {line.strip()[:160]}", excerpt, sig=sig)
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

    def _incident(self, kind, summary, evidence, sig=None):
        self.ledger.record("detected", incident_kind=kind, summary=summary)
        if sig and self._cooling_down(sig):
            self.ledger.record("skipped", incident_kind=kind, reason="cooldown", signature=sig)
            return False
        self.state["seq"] += 1
        iid = f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{self.state['seq']:03d}"
        self.ledger.record("incident_opened", incident=iid, incident_kind=kind, summary=summary)
        self.ledger.set_status(open_incident=iid, summary=summary, **self._snapshot())
        feedback = None
        for attempt in range(1, self.t.max_attempts + 1):
            ok, feedback = self._attempt(iid, attempt, kind, summary, evidence, feedback)
            if ok:
                self.ledger.record("incident_resolved", incident=iid, attempts=attempt, sha=self.state["good_sha"])
                self._ensure_up()
                self.ledger.set_status(open_incident=None, **self._snapshot())
                return True
        self.ledger.record("incident_escalated", incident=iid, attempts=self.t.max_attempts, last_feedback=(feedback or "")[-600:])
        if sig:
            self.state["cooldown"][sig] = time.time() + self.t.cooldown_s
        self._ensure_up()
        self.ledger.set_status(open_incident=None, escalated=iid, **self._snapshot())
        return False

    def _attempt(self, iid, attempt, kind, summary, evidence, feedback):
        """One candidate fix. Returns (promoted, feedback_for_next_attempt)."""
        branch = f"heal/{iid}-a{attempt}"
        wt = self.worktrees / f"{iid}-a{attempt}"
        base = self.state["good_sha"]
        try:
            self.repo.add_worktree(wt, branch, base)
            files = self._context_files(wt, evidence)
            diff = self.proposer.propose(self._task(kind, summary), evidence, files, feedback)
            touched = changed_files(diff)
            self.ledger.record("proposed", incident=iid, attempt=attempt, files=touched)

            violations = self.policy.check(diff)
            if violations:
                reason = "policy rejected: " + "; ".join(violations)
                self.ledger.record("rejected", incident=iid, attempt=attempt, reason=reason)
                return False, reason

            baseline = self._baseline(wt, base)
            sha = self.repo.commit_diff(wt, diff, f"heal({kind}): {summary}"[:72], touched, self.scratch)

            failed, sane, output = self._run_tests(wt)
            new_failures = sorted(failed - baseline)
            if not sane or new_failures:
                reason = (
                    "tests did not run cleanly" if not sane
                    else "new test failures: " + ", ".join(new_failures)
                )
                self.ledger.record("gate_failed", incident=iid, attempt=attempt, reason=reason, sha=sha)
                return False, f"{reason}\n{output[-3000:]}"
            self.ledger.record("gate_passed", incident=iid, attempt=attempt, sha=sha, baseline_failures=sorted(baseline))
            return self._promote(iid, attempt, sha, base)
        except Exception as exc:  # the agent must survive a bad model reply or a git error
            reason = f"{type(exc).__name__}: {exc}"
            self.ledger.record("attempt_error", incident=iid, attempt=attempt, reason=reason[:500])
            return False, reason
        finally:
            self.repo.drop_worktree(wt)

    def _promote(self, iid, attempt, sha, previous):
        self.repo.checkout(self.live, sha)
        if self.app.restart(self.t.ready_timeout_s):
            time.sleep(self.t.verify_window_s)
            errors = self._new_errors()
            if not errors:
                self.state["good_sha"] = sha
                self._save()
                self.ledger.record("promoted", incident=iid, attempt=attempt, sha=sha, previous=previous)
                return True, ""
            reason = "errors appeared after deploy: " + errors
        else:
            reason = "app not healthy after deploy"
        self.repo.checkout(self.live, previous)
        self.app.restart(self.t.ready_timeout_s)
        self.ledger.record("rollback", incident=iid, attempt=attempt, sha=sha, restored=previous, reason=reason)
        return False, reason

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
        r = run(self.t.test_cmd, cwd=wt, timeout=self.t.test_timeout_s)
        failed = set(FAILED_LINE.findall(r.output))
        sane = bool(TEST_SUMMARY.search(r.output))
        return failed, sane, r.output

    def _baseline(self, wt, sha):
        """Failing tests before any change. Cached per commit."""
        key = sha
        cached = self.state["baseline"].get(key)
        if cached is not None:
            return set(cached)
        failed, _, _ = self._run_tests(wt)
        self.state["baseline"][key] = sorted(failed)
        return failed

    # ---- context and wording --------------------------------------------

    def _context_files(self, wt, evidence):
        candidates = []
        for p in sorted(Path(wt).rglob("*")):
            if not p.is_file() or ".git" in p.parts:
                continue
            rel = p.relative_to(wt).as_posix()
            if not self.policy.path_ok(rel):
                continue
            if p.stat().st_size > FILE_LIMIT:
                continue
            candidates.append((rel, p))
        # Files named in the evidence come first, so they survive the budget.
        candidates.sort(key=lambda rp: (Path(rp[0]).name not in evidence, rp[0]))
        files, used = {}, 0
        for rel, p in candidates:
            text = p.read_text(errors="replace")
            if used + len(text) > CONTEXT_BUDGET:
                continue
            files[rel] = text
            used += len(text)
        return files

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
