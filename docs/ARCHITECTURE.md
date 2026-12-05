# Code Healer: architecture

## Goal

Keep any application running. When it fails, or when a new requirement arrives, an agent
reads the evidence, proposes a code change, proves the change is safe, deploys it, and
records everything. It must work with any software, so the agent knows nothing about the
application except what a **target file** tells it.

## Non-goals (v1)

- Changing data stores or historical records. Schema or data migrations are refused
  automatically; they need a separate, reviewed process.
- Merging into the user's main branch. Healed code lives on `heal/*` branches and is
  deployed to a live checkout. A human can merge later.
- Cloud deployment. Runs locally or on a VM. A Cloud Run deployer can be added behind the
  same interface.

## The target contract (what makes it plug-and-play)

Any app can be healed if it provides five things, written in one TOML file:

| Need | Key | Example |
|---|---|---|
| Source code as a git repo | `repo` | `/path/to/app` |
| How to run it | `start_cmd` | `["python", "app.py"]` |
| How to know it is up | `health_url` | `http://127.0.0.1:5000/health` |
| How to test it | `test_cmd` | `["python", "-m", "pytest", "-q"]` |
| Where errors show up | `error_patterns` | `["Traceback"]` |

Optional: `requirements_dir` (markdown files that are new requirements), `copy_into_live`
(untracked runtime files such as `.env`), `allowed_paths`, `denied_paths`, and limits.

## Components

```
           +-----------------------------------------------+
           |                  healer (agent)               |
  watch -->| Supervisor -> Detector -> Incident -> Healer  |
           |   (run app,    (health,    (evidence,   (attempt loop)
           |    health)      logs,       dedupe)        |
           |                 requirements)                |
           +-----------------------------------------------+
                  |               |                 |
            Proposer          Policy            Gates          Deployer
          (LLM: diff)    (what may change)   (tests, no     (live checkout,
                                              regressions)    restart, rollback)
                  |
              Ledger (events.jsonl, status.json) --> Dashboard
```

| Module | Responsibility |
|---|---|
| `config.py` | Load and validate the target file. |
| `supervisor.py` | Start, stop, and restart the app process. Health checks. Read new log output. |
| `repo.py` | Git operations: worktrees, applying diffs, commits, the live checkout. |
| `policy.py` | Decide whether a proposed diff may be applied (paths, size). |
| `proposer.py` | Ask the LLM for a unified diff. Parse the reply. |
| `agent.py` | The state machine: detect, heal, verify, promote or roll back. |
| `events.py` | Append-only event log and status file. |
| `dashboard.py` | Serve the dashboard and its JSON API. |

## Healing loop

```
tick every N seconds:
  app exited?              -> incident "crash"
  health failing N times?  -> incident "unhealthy"
  new error in app log?    -> incident "error" (deduplicated by signature)
  new file in requirements -> incident "requirement"

incident (up to max_attempts):
  1. worktree on branch heal/<id>-a<n> from the last good commit
  2. proposer returns a unified diff (given evidence, relevant files, last failure)
  3. policy check: allowed paths only, no protected tests, size limits
  4. apply and commit the diff
  5. gate: test suite must run and must not add any new failing test
     (failures already present before the change are allowed)
  6. promote: check out the commit in the live checkout, restart the app,
     wait for health, wait a verify window, and check the log for new errors
  7. if any step fails after promotion: roll back to the last good commit and restart
  8. if all attempts fail: escalate, keep (or restore) the last good version running,
     and start a cooldown for that signature
```

The app is never left on unverified code. Until a candidate passes every gate, the live
checkout still holds the last good commit.

## Safety rails

- **Never touch data or secrets.** Denied paths: `.env*`, keys, `.git/`, tests, `conftest.py`.
- **Tests are a fixed contract.** The agent cannot change tests to make them pass.
- **No new failures.** The gate compares failing tests with a baseline taken before the change.
- **Small changes only.** Limits on number of files and changed lines.
- **Bounded retries.** `max_attempts` per incident, then escalation.
- **Cooldown.** The same error signature is not retried for `cooldown_s` after escalation.
- **Audit.** Every proposal, rejection, gate result, promotion, and rollback is an event.
  Healing branches are kept after the run.
- **Provider keys stay in the process environment**, read from `env_file`, and are never written
  to the event log. The dashboard only shows the last 4 characters if a key is displayed.

## Data-safety stance

The agent sees only source files and logs. It cannot run data migrations. A patch that
changes a file matching a `denied_paths` pattern (for example `migrations/*`) is rejected.
When real storage exists, add a replay check: re-run recent recorded requests through the
new code and compare responses. The calc app already keeps the last 5 transactions in CSV, which is
a small version of this.

## Plan

1. **Done in this repo:** target contract, supervisor, git worktree flow, policy, gates,
   promote and rollback, event log, dashboard, tests with a fake proposer, and an end-to-end
   test that heals a real crash in a small HTTP app.
2. Requirements from GitHub issues instead of a folder.
3. Replay check against recorded requests (once storage exists).
4. Deployer for Cloud Run (same interface as the local live checkout).
5. Human review queue for patches that touch more than the configured paths.
