# Target file reference

A target file is a TOML file that describes one app. The healer knows nothing about the app
except what this file says. Start from [targets/template.toml](../targets/template.toml) and
check it with `python -m healer check <target>`.

Relative paths in the file are relative to the file itself. `state_dir` must be outside `repo`.

## Required

| Key | Meaning | Example |
|---|---|---|
| `name` | Name used in events, notifications and the dashboard | `"calc-node"` |
| `repo` | The app's git repository. The healer runs its last commit, not your working files | `"/home/jupyter/calc-node"` |
| `state_dir` | Folder for the live checkout, worktrees, logs and events | `"/home/jupyter/calc-node-state/calc-node"` |
| `start_cmd` | Command that starts the app, run in the live checkout | `["node", "server.js"]` |
| `test_cmd` | Command that runs the tests, run in a checkout of the candidate fix | `["python", "-m", "pytest", "-q"]` |

## Running and health

| Key | Default | Meaning |
|---|---|---|
| `health_url` | none | URL that returns HTTP 200 when the app is up. Also the base URL for probes and for re-sending failing requests |
| `health_cmd` | none | Command that exits with 0 when the app is up. Used instead of `health_url` |
| | | With neither, the app is healthy while its process runs |
| `env` | `{}` | Environment variables for the app, e.g. `PORT = "5300"` (a `[env]` table) |
| `env_file` | none | File with `ANTHROPIC_API_KEY=...`, loaded into the healer's process |
| `copy_into_live` | `[]` | Untracked files copied from `repo` into the live checkout, e.g. `[".env"]` |
| `setup_cmd` | `[]` | Command run before tests and before the app starts, e.g. `["npm", "ci"]` |
| `ready_timeout_s` | `30` | Seconds the app has to become healthy after a start |
| `check_interval_s` | `5` | Seconds between checks |
| `failure_threshold` | `3` | Failed health checks in a row before an `unhealthy` incident |
| `restart_backoff_s` | `2` | Wait before restarting after a crash; doubles each time, at most 300 seconds |
| `max_crashes` | `5` | Crashes in a row before the healer stops restarting (`crash_loop`) |

## Detecting failures

| Key | Default | Meaning |
|---|---|---|
| `error_patterns` | `["Traceback"]` | Regexes. A matching line in the app's output opens an `error` incident |
| `access_log_pattern` | common access-log format | Regex for a request line, with named groups `method`, `path` and `status`. Used to find the request that failed and re-send it after a fix. See below |
| `probes` | `[]` | Paths requested on every check, e.g. `["/calc?a=3&b=4&op=mul"]`. A 5xx or no answer opens a `probe` incident |
| `test_every_s` | `300` | Seconds between test runs on the live commit. A new failing test opens a `tests` incident. `0` turns it off |
| `requirements_dir` | none | Folder of `.md` files; each new file is a requirement to implement |

## Tests and the gate

| Key | Default | Meaning |
|---|---|---|
| `test_format` | `"pytest"` | `pytest`, `jest` or `go`. Sets `failure_pattern` |
| `failure_pattern` | from `test_format` | Regex whose first group is a failing test's id. If the runner fails and prints no ids, the exit code decides |
| `test_env` | `{}` | Extra environment variables for the test command |
| `test_timeout_s` | `300` | Seconds a test run may take |
| `known_failures` | none | Test ids the owner accepts as already failing. If unset, the baseline is measured |
| `auto_baseline` | `true` | If the starting commit has failing tests, use the newest passing ancestor (up to 10 back) as the baseline |

## What the model sees and may change

| Key | Default | Meaning |
|---|---|---|
| `model` | `"claude-sonnet-5-5"` | Model used for fixes |
| `allowed_paths` | common source and text files | Glob patterns of files the healer may change |
| `denied_paths` | secrets, `.git`, tests, `conftest.py` | Glob patterns never changed. Overrides `allowed_paths` |
| `send_tests_to_model` | `true` | Send test files in scope to the model read-only. Secrets are never sent |
| `max_files` | `3` | Files one fix may change |
| `max_lines` | `200` | Lines one fix may change |
| `max_attempts` | `3` | Fixes tried per incident before escalating |
| `review_paths` | `[]` | Glob patterns. A passing fix that touches one is held on its branch, not deployed |

## Deploying and limits

| Key | Default | Meaning |
|---|---|---|
| `verify_window_s` | `5` | Seconds the app must stay healthy and error-free after a deploy |
| `cooldown_s` | `600` | Seconds before the same error signature is tried again after it escalated |
| `max_deploys_per_hour` | `5` | Deploys per rolling hour |
| `max_model_calls_per_day` | `50` | Model calls per UTC day, counted in `budget_file` |
| `budget_file` | `~/.local/state/code-healer/model_calls.json` | Shared count of model calls. Targets naming the same file share one limit |
| `commit_author` | `"code-healer <healer@localhost>"` | Author of healed commits |
| `auto_push` | `false` | Push each `heal/` branch to `origin` as soon as it is committed |

## Notifications and dashboard

| Key | Default | Meaning |
|---|---|---|
| `notify_cmd` | `[]` | Command run for each incident event (`incident_opened`, `incident_resolved`, `incident_escalated`, `incident_held`, `app_restarted`), with the event as JSON on stdin |
| `dashboard_port` | `8800` | Port of the dashboard, on `127.0.0.1` |

## Log formats: `access_log_pattern`

After deploying a fix for a failed request, the healer re-sends that request (GET and HEAD
only) to confirm the fix. To find it, it reads the request line that follows the error in the
app's output. The pattern needs three named groups: `method`, `path` and `status`.

| App logs like | Pattern |
|---|---|
| Flask, Django, nginx, Apache: `"GET /calc?a=1 HTTP/1.1" 500` | default, no setting needed |
| JSON lines: `{"method":"GET","url":"/calc?a=1","status":500}` | `'"method":"(?P<method>\w+)","url":"(?P<path>[^"]+)","status":(?P<status>\d+)'` |
| Plain text: `GET /calc?a=1 -> 500` | `'(?P<method>[A-Z]+) (?P<path>/\S*) -> (?P<status>\d{3})'` |

Use single quotes in TOML for regexes, so backslashes stay as written. If no request line is
found, the fix is still tested and checked for new errors, but the request is not re-sent.

## Test runners: `failure_pattern`

| Runner | Setting |
|---|---|
| pytest | default |
| unittest | `failure_pattern = '^(?:FAIL\|ERROR): (\S+) \('` |
| Jest | `test_format = "jest"` |
| go test | `test_format = "go"` |
| node:test (TAP) | `test_cmd = ["node", "--test", "--test-reporter=tap", "test/*.test.js"]`, `failure_pattern = '^not ok \d+ - (.+)$'` |
| Runner that prints no test names | `failure_pattern = '(?!)'`. The exit code decides |
