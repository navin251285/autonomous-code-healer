# Code Healer: architecture

## Goal

Keep any application running. When it fails while live, or when a new requirement arrives, an
agent reads the evidence, proposes a code change, proves the change is safe, deploys it,
confirms the failure is gone, and records everything. It must work with any software, so the
agent knows nothing about the application except what a **target file** tells it.

## Non-goals (v1)

- Changing data stores or historical records. Schema and data changes are out of scope; they
  need a separate, reviewed process.
- Merging into the user's main branch. Healed code lives on `heal/*` branches and is deployed
  to a live checkout. A human merges.
- Cloud deployment. The healer runs the app as a local process, on a laptop or a VM. A deployer
  for Cloud Run or Kubernetes can be added behind the same promote and rollback steps.

## The target contract

Any app can be healed if it provides these, in one TOML file
([CONFIGURATION.md](CONFIGURATION.md) lists every key):

| Need | Key | Example |
|---|---|---|
| Source code as a git repo | `repo` | `/path/to/app` |
| How to run it | `start_cmd` | `["node", "server.js"]` |
| How to know it is up | `health_url`, `health_cmd`, or process status | `http://127.0.0.1:5300/health` |
| How to test it | `test_cmd`, `failure_pattern` or `test_format` | `["python", "-m", "pytest", "-q"]` |
| What an error looks like in its output | `error_patterns` | `["Traceback"]`, `['"level":"error"']` |
| How a request line looks in its output (optional) | `access_log_pattern` | named groups `method`, `path`, `status` |

The language, framework, test runner and log format are all described by these keys, so the
same healer code runs Python, Node.js and Go apps.

## Components

```
            +------------------------------------------------------------+
            |                       healer (agent.py)                    |
  app  ---> |  Supervisor ──> Detection ──> Incident ──> attempt loop     |
 output     |  (process,     (log errors,   (evidence,   (up to          |
 health     |   health,       crash/kill,    signature,   max_attempts)  |
            |   log reads)    probes, tests, cooldown)                   |
            |                 requirements)                              |
            +------------------------------------------------------------+
                  │                 │                │              │
              Proposer           Policy            Gate          Promote
           (model: diff;    (paths, size,    (test suite: no   (deploy, restart,
            code + tests     review hold)     new failures)     verify, re-send the
            read-only)                                          request, or roll back)
                  │
              Ledger (events.jsonl, status.json, state.json) ──> Dashboard, notifications
```

| Module | Responsibility |
|---|---|
| `config.py` | Load and validate the target file. Default allowed, secret and test paths. |
| `supervisor.py` | Start, stop and restart the app process. Health by URL, command or process status. Read new log output, and the output of the current run only. |
| `evidence.py` | Pull evidence out of logs: Python tracebacks, and request lines in any format (`access_log_pattern`). Decide which requests are safe to re-send. |
| `probes.py` | Send HTTP requests to the app: probes, and re-sending a failed request after a fix. |
| `agent.py` | The healing loop: detect, collect evidence, propose, gate, promote, verify, roll back, escalate. Limits, cooldowns and crash backoff. |
| `proposer.py` | Ask the model for a unified diff. Build the prompt (evidence, editable files, read-only tests, last failure). Repair common diff mistakes. |
| `policy.py` | Decide whether a proposed diff may be applied: allowed paths, denied paths, size. |
| `repo.py` | Git: worktrees, applying and committing diffs, the live checkout, pushing branches. |
| `publish_guard.py` | Before a push: block secrets, key files and personal emails. |
| `check.py` | Pre-flight check of a target in a throwaway worktree. |
| `events.py` | Append-only event log, status file and persistent state. |
| `dashboard.py` | Serve the dashboard page and its JSON API. |
| `shell.py` | Run commands with a timeout. |

## Healing loop

```
every check_interval_s:
  process gone?
    killed by a signal, no stack trace from this run  -> restart on the last good commit (no model call)
    otherwise                                         -> incident "crash"
  health failing failure_threshold times              -> incident "unhealthy"
  new line matching error_patterns                    -> incident "error"  (the request that hit it is kept)
  probe returns 5xx or no answer                      -> incident "probe"  (the probe path is kept)
  scheduled test run has a new failing test           -> incident "tests"
  new requirement file                                -> incident "requirement"

incident (blocked first if paused, over the deploy limit, or over the model budget):
  for attempt in 1..max_attempts:
    1. worktree on branch heal/<id>-a<n> from the last good commit
    2. context: files named in the evidence first, then tests (read-only), then other source,
       within a size budget. Secrets are never included.
    3. the model returns a unified diff (task, evidence, files, tests, last failure)
    4. policy: allowed paths only, never tests or secrets, size limits
    5. commit the diff (and push the branch if auto_push)
    6. gate: the test suite must finish and add no failing test beyond the baseline
    7. review hold: a fix touching review_paths stops here, on its branch
    8. promote: check out the commit in live, restart, wait for health, wait verify_window_s,
       check the log for new errors, re-send the failing request (GET/HEAD) and require a
       non-5xx answer with no new error
    9. any failure after promotion: roll back to the last good commit, restart, and give the
       reason to the next attempt
  all attempts failed: escalate, keep the last good version running, cool down the signature
```

The app is never left on unverified code. Until a candidate passes every step, the live
checkout holds the last good commit.

## Safety rails

- **Never touch data or secrets.** Secrets (`.env*`, keys, `.git/`) are never changed and never
  sent to the model.
- **Tests are a fixed contract.** The model sees tests read-only and cannot change them.
- **No new failures.** The gate compares failing tests with a baseline: `known_failures`, the
  newest passing ancestor commit, or the measured failures of the starting commit.
- **Proof the failure is gone.** The request that failed is re-sent after the deploy. Only GET and
  HEAD requests are re-sent, so the check cannot change data.
- **Small changes only.** Limits on files and changed lines per fix.
- **Bounded retries.** `max_attempts` per incident, then escalation and a cooldown per signature.
- **Bounded cost and churn.** Model calls per day (shared across targets) and deploys per hour.
- **Restarts are not fixes.** An external kill is restarted without a code change. Crash loops
  back off and stop after `max_crashes`.
- **Human control.** A pause switch, review paths, notifications, and no merging.
- **Audit.** Every step is an event in `events.jsonl`. Healing branches are kept.
- **Keys stay in the process environment,** read from `env_file`, and are never written to events,
  prompts or the dashboard. Pushes pass through `publish_guard.py`.

## Data-safety stance

The agent sees only source files, tests and logs. It cannot run data migrations. Re-sending
a failed request is limited to GET and HEAD. When real storage exists, add a replay check:
re-run recorded requests through the new code and compare the responses.

## Plan

Done: the target contract, supervisor, git worktree flow, policy, gate, promote and rollback,
event log, dashboard, probes, scheduled tests, crash backoff, review hold, notifications, test
runner adapters, automatic baseline, re-sending the failing request, external-kill restarts,
any log format, and read-only tests for the model. Verified live on Python, Node.js and Go apps,
including three microservices healed in parallel.

Next:

1. A deployer for Cloud Run or Kubernetes, behind the same promote and rollback steps.
2. Log sources other than the app's output, such as Cloud Logging.
3. Requirements from GitHub issues instead of a folder.
4. Replay of recorded requests, including POST, against a copy of the data.
