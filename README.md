# Code Healer

An agent that keeps an application running and repairs it. It watches the app while it is live.
When something fails, it collects the evidence, asks an LLM for a small code fix, tests the
fix, deploys it, confirms the original failure is gone, and records every step. If anything
goes wrong, it rolls back to the last good version.

It works with any app in any language that it can start, test and read logs from. You
describe the app in one target file; no healer code changes are needed.

## How it works

```
watch the live app ──> failure detected ──> evidence ──> model proposes a diff
                                                              │
     ┌────────────────────────────────────────────────────────┘
     ▼
policy check ──> commit on heal/ branch ──> run the test suite ──> deploy and restart
(paths, size)                               (no new failures)          │
                                                                       ▼
                     resolved <── re-send the failing request, check logs and health
                                         │ still failing
                                         ▼
                              roll back, retry with feedback, or escalate
```

What it watches:

| Signal | Example | Incident |
|---|---|---|
| Error in the app's log | a traceback, a JSON line with `"level":"error"` | `error` |
| Process exits with an error | exit code 1 with a stack trace | `crash` |
| Process killed from outside | SIGKILL, no stack trace | restarted, no code change |
| Health check fails repeatedly | `/health` stops answering | `unhealthy` |
| Probe returns 5xx | `probes = ["/calc?a=1&b=2&op=add"]` | `probe` |
| Scheduled test run finds a new failure | a silent wrong answer | `tests` |
| New requirement file | `requirements/round.md` | `requirement` |

## Quick start

```
pip install -r requirements.txt
cp targets/template.toml targets/myapp.toml     # fill in the values
python -m healer check targets/myapp.toml       # pre-flight check; must end with "ready"
python -m healer run targets/myapp.toml         # start healing
```

Put `ANTHROPIC_API_KEY=...` in the env file the target's `env_file` points to. Keep it out of
the repo. The dashboard is at `http://127.0.0.1:<dashboard_port>/` (default 8800).

| Command | What it does |
|---|---|
| `python -m healer check <target>` | Pre-flight: repo, commands, key, baseline tests, app start and health. Changes nothing. |
| `python -m healer run <target>` | Start the app and keep healing it. Ctrl+C stops the healer and the app. |
| `python -m healer once <target>` | Start the app, run one check, stop. For debugging. |
| `python -m healer pause <target>` | Kill switch: stop healing; the app keeps running. |
| `python -m healer resume <target>` | Turn healing back on. |
| `python -m healer dashboard <target>` | Serve the dashboard for an existing state folder. |

## Any app, any log format

The target file tells the healer how to run, test and read the app. All settings are in
[docs/CONFIGURATION.md](docs/CONFIGURATION.md); [docs/ONBOARDING.md](docs/ONBOARDING.md) walks
through adding an app.

| Need | Settings |
|---|---|
| Run it and know it is up | `start_cmd`, then `health_url`, `health_cmd`, or neither (process status) |
| Test it | `test_cmd`, plus `test_format` (pytest, jest, go) or a `failure_pattern` regex |
| Recognise an error | `error_patterns`, e.g. `["Traceback"]` or `['"level":"error"']` |
| Find the failing request | `access_log_pattern`, if the app's request lines are not in the common access-log format |

Verified live with the real model:

| App | Stack | Logs | Tests |
|---|---|---|---|
| calc-poc | Python, Flask | access log and tracebacks | pytest |
| calc-micro | three Flask microservices, one healer each | access log and tracebacks | pytest per service |
| calc-node | Node.js, no framework | JSON lines | node:test |
| jest-app, go-app | Node.js, Go | text | Jest, go test |

## What the healer will and will not change

- It changes only files matching `allowed_paths`, and never files matching `denied_paths`.
- It never changes tests, `conftest.py`, `.env` files, keys or `.git/`. Tests are sent to the
  model **read-only**, so a fix matches the expected behaviour (`send_tests_to_model`, on by
  default). Secrets are never sent to the model.
- Each fix touches at most `max_files` files and `max_lines` lines.
- A fix is deployed only if the test suite runs and adds no new failing test. Tests that were
  already failing (`known_failures`, or the automatic baseline) do not block it.
- After deploying, the app must be healthy and log no new errors for `verify_window_s`. If the
  incident came from a request (a probe, or a GET/HEAD 5xx in the log), that request is sent
  again and must now succeed. Otherwise the fix is rolled back and the model gets the result as
  feedback. POST and other requests are never re-sent, because they may change data.
- An app killed from outside (a signal with no stack trace from that run) is restarted on the
  last good commit. No model call, no code change.
- Fixes are committed to `heal/<incident>-a<attempt>` branches. Your branch is never changed and
  nothing is merged. Branches are pushed only if `auto_push = true`.

## Safety controls

- **Pause:** `python -m healer pause <target>`. The app keeps running on its current version.
- **Deploy limit:** `max_deploys_per_hour` (default 5). Then incidents escalate without a model call.
- **Model budget:** `max_model_calls_per_day` (default 50), shared by every target that uses the
  same `budget_file`. Then incidents escalate without a model call.
- **Review hold:** a passing fix that touches `review_paths` stays on its branch and is not deployed.
- **Retries and cooldown:** `max_attempts` per incident; the same error is not retried for `cooldown_s`.
- **Crash loops:** restarts back off (`restart_backoff_s`) and stop after `max_crashes` in a row.
- **Notifications:** `notify_cmd` receives each incident event as JSON on stdin.

## Where things are written

Everything is under the target's `state_dir`:

- `events.jsonl`: every step, one JSON event per line (see the list below).
- `status.json`: current app status, for the dashboard.
- `state.json`: last good commit, incident counter, cooldowns, baselines.
- `logs/app.log`: the app's output.
- `live/`: the checkout the app runs from.

Main events, in the order of a successful repair: `detected`, `incident_opened`, `model_usage`,
`proposed`, `gate_passed`, `replayed`, `promoted`, `incident_resolved`. Others: `rejected`
(policy), `gate_failed`, `rollback`, `attempt_error`, `review_required`, `incident_escalated`,
`restarted` (external kill), `crash_loop`, `skipped` (cooldown), `test_run`, `pushed`, `started`, `stopped`.

## Limits

- **Local processes only.** It deploys by checking out the fix and restarting the process. There
  is no deployer for Docker, Kubernetes or Cloud Run yet.
- **Logs from the app's own output.** It reads stdout and stderr, not Cloud Logging or other log stores.
- **The tests are the safety gate.** A fix can only be as safe as the tests that check it; weak
  tests let a fix through that breaks behaviour nobody tests.
- **Small fixes only,** by design: no dependency, schema or data changes.
- **POST requests are not re-sent** to confirm a fix; the tests and the logs still apply.

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Design, components, the healing loop, safety rails |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | Every target setting, with defaults |
| [docs/ONBOARDING.md](docs/ONBOARDING.md) | Adding a new app, with examples for other stacks and log formats |
| [docs/TESTING.md](docs/TESTING.md) | Manual test guide: each behaviour, its cost in model calls, what to expect |
| [docs/AGENT_RULES.md](docs/AGENT_RULES.md) | Draft rules for autonomous agents |
| [docs/TODO.md](docs/TODO.md) | Done and open work |
| [demo/README.md](demo/README.md) | Scripted live demo on calc-poc |

## Tests

```
python -m pytest -q
```

112 tests, about a minute. They use a fake model, so they cost nothing and need no key. The
end-to-end tests run real HTTP apps: the healer must fix a crash, refuse to edit tests, keep a
failing patch out of live, roll back a fix that does not fix the failing request, and restart
an externally killed app without a model call.
