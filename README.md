# Code Healer

An agent that keeps an application running. When the app fails, or a new requirement
appears, it reads the evidence, proposes a code change with an LLM, proves the change is
safe, deploys it, and records every step. It works with any app that describes itself in a
target file. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design.

## Quick start

```
pip install -r requirements.txt
```

1. Write a target file (see `targets/calc.toml`). It needs the app's git repo, how to start
   it, a health URL, a test command, and the log patterns that mean "error".
2. Put `ANTHROPIC_API_KEY` in the env file the target points to.
3. Run the healer:

   ```
   python -m healer run targets/calc.toml
   ```

4. Open the dashboard at http://127.0.0.1:8800/ (port set by `dashboard_port`).

Other commands:

- `python -m healer once <target>`: start the app, run one check, stop. Useful for debugging.
- `python -m healer dashboard <target>`: serve the dashboard for an existing state folder.

## What the healer will and will not change

- It changes only source files that match `allowed_paths` (default: common source and text files).
- It never changes tests, `conftest.py`, `.env` files, keys, or `.git/`. Tests are sent to the
  model read-only, so a fix matches the expected behaviour (`send_tests_to_model`, on by default).
  Secrets are never sent.
- Each change touches at most `max_files` files and `max_lines` lines.
- A change is applied only if the test suite runs and adds no new failing test. Failures that
  already existed before the change are allowed.
- The healed commit is deployed to a live checkout, the app is restarted, and it must stay
  healthy and error-free for `verify_window_s`. Otherwise it is rolled back.
- If the incident came from a failing request (a probe, or a GET/HEAD 5xx in the app's log; see
  `access_log_pattern` for log formats other than the common access-log format),
  that request is sent again after the deploy. If it still fails, the fix is rolled back and the
  model gets the result as feedback. Other methods, such as POST, are never re-sent.
- If the app is killed from outside (a signal, and no traceback from that run), it is restarted
  on the last good commit without asking the model for a code change.
- Healed commits go to `heal/<incident>-a<attempt>` branches. The user's branch is never
  changed. Merging is a human decision.

## Where things are written

Everything is under the target's `state_dir`:

- `events.jsonl`: every detection, proposal, rejection, gate result, promotion, and rollback.
- `status.json`: the current app status for the dashboard.
- `state.json`: last good commit, incident counter, cooldowns, processed requirements.
- `logs/app.log`: the app's output.
- `live/`: the checkout the app runs from.

## Tests

```
pytest -q
```

The end-to-end tests run a real HTTP app with a divide-by-zero bug and check that the healer
fixes it and keeps the app up. They also check that the healer refuses to edit tests, refuses
a patch that breaks the tests, and implements a requirement from a file. The LLM is replaced by
a fake in these tests.

## Status

- Working: detection (crash, unhealthy, error log, requirement file), policy, the test gate,
  promotion and rollback, cooldowns, event log, dashboard, end-to-end tests.
- Verified live with the real model on: calc-poc (Python, Flask access logs), calc-micro (three
  Flask microservices, one healer each, healed in parallel) and calc-node (Node.js, JSON-lines
  logs, node:test). Each run: error detected from the log, fix proposed, tests pass, deployed,
  failing request re-sent and answered correctly, app restarted. External kills are restarted
  without a code change.
- Not built yet: requirements from GitHub issues, a Cloud Run deployer, replay checks against
  recorded data, and a human review queue for risky changes.

## Adding another app

See [docs/ONBOARDING.md](docs/ONBOARDING.md) and `targets/template.toml`. The healer works with
any app it can start, test and read logs from, in any language:

- `start_cmd`, `health_url` (or `health_cmd`): how to run it and check that it is up.
- `test_cmd` and `failure_pattern` (or `test_format`): how to run its tests and read failing test ids.
- `error_patterns`: what an error looks like in its log, e.g. `'"level":"error"'` for JSON logs.
- `access_log_pattern`: how a request line looks in its log, if not the common access-log format.

Always run the pre-flight check before the healer runs on a new target:

```
python -m healer check targets/<name>.toml
```

## Safety controls

- **Pause (kill switch):** `python -m healer pause <target>` stops all healing. The app keeps
  running on its current version. `python -m healer resume <target>` turns healing back on.
- **Deploy limit:** `max_deploys_per_hour` (default 5). Once reached, incidents are escalated
  without a model call.
- **Model budget:** `max_model_calls_per_day` (default 50). Once reached, incidents are
  escalated without a model call.

## How to test everything

Run all commands from the `code-healer` folder.

### 1. Unit and end-to-end tests

```
python -m pytest -q
```

Expected: `33 passed`. These tests use a fake model, so they cost nothing and need no API key.

### 2. Check the calc target

```
python -m healer check targets/calc.toml
```

Expected: every line is `OK` and the last line is `ready`. This confirms the calc clone,
the commands, the env file, the baseline tests, and that the app starts and answers its health
check. It checks that a key is set, not that the key works.

### 3. Start the healer

Terminal 1:

```
python -m healer run targets/calc.toml
```

The dashboard is at http://127.0.0.1:8800/. Leave this terminal running.

### 4. Trigger the divide-by-zero fault

Terminal 2:

```
curl "http://127.0.0.1:5050/calc?a=1&b=0&op=div"
```

Expected: HTTP 500. This is the divide-by-zero bug.

### 5. Watch what the healer does

- Dashboard: refresh http://127.0.0.1:8800/
- Or read the event log: `tail -f <state_dir>/events.jsonl`

What you see depends on the model key:

- **Key invalid:** `attempt_error` with `401` three times, then `incident_escalated`.
  The app stays up.
- **Key valid:** `incident_opened`, `proposed`, `gate_passed`, `promoted`,
  `incident_resolved`. Then the same curl command returns HTTP 400 instead of 500.

The healed code is on a `heal/...` branch in `<clone-of-calc>`. Your `calc-poc` repo is not changed.

### 6. Test the pause switch

Terminal 3:

```
python -m healer pause targets/calc.toml     # healing stops, the app keeps running
python -m healer resume targets/calc.toml    # healing starts again
```

While paused, repeat step 4. The dashboard shows `paused` and no new incident opens.

### 7. Stop everything

Press Ctrl+C in terminal 1. Then confirm port 5050 is free:

```
ss -ltn | grep 5050 || echo "port 5050 free"
```

### Where things are written

- Event log and status: `<state_dir>/events.jsonl` and `<state_dir>/status.json`
- App output: `<state_dir>/logs/app.log`
- Healed branches: `<clone-of-calc>` (`git branch --list 'heal/*'`)

### If something goes wrong

- **`check` shows FAIL:** fix the line it names, then run `check` again.
- **Port 5050 or 8800 in use:** stop the process using it, or change `[env] APP_PORT` or
  `dashboard_port` in the target file.
- **Model errors (401):** the key in `<code-healer>/.env` is invalid. Replace it, then
  run `run` again.
- **Stuck paused:** run `python -m healer resume targets/calc.toml`.

## Test: fault injection on calc-poc and automated repair

This uses the `calc-poc` target, which runs your calc-poc repo. Your working files are not
changed. Fixes go to `heal/...` branches in calc-poc's git history.

### Before you start

1. **Valid model key.** Put a working `ANTHROPIC_API_KEY` in the calc-poc `.env` file
   (the one the target's `env_file` points to). The healer cannot fix anything without it.
   A rejected key shows up as `401` in the event log.
2. **Ports free.** Nothing may be listening on 5000 or 8801:

   ```
   ss -ltn | grep -E ":(5000|8801) " || echo "free"
   ```

3. **Pre-flight check.** It must end with `ready`:

   ```
   cd code-healer
   python -m healer check targets/calc-poc.toml
   ```

### Steps

1. **Start the healer** (terminal 1). It starts its own copy of calc-poc on port 5000:

   ```
   cd code-healer
   python -m healer run targets/calc-poc.toml
   ```

2. **Trigger the fault** (terminal 2). Division by zero is an error the healer can detect:

   ```
   curl -i "http://127.0.0.1:5000/calc?a=1&b=0&op=div"
   ```

   Expected: `HTTP/1.1 500`.

3. **Watch the healer** (terminal 3). Open the dashboard at http://127.0.0.1:8801/, or run:

   ```
   tail -f <state_dir>/events.jsonl
   ```

   `<state_dir>` is the `state_dir` in your target file. With a valid key, the events come in
   this order: `detected`, `incident_opened`, `proposed`, `gate_passed`, `promoted`,
   `incident_resolved`.

4. **Confirm the fix** (terminal 2):

   ```
   curl -i "http://127.0.0.1:5000/calc?a=1&b=0&op=div"
   ```

   Expected after a promotion: a 4xx response instead of 500.

5. **Find the healed code** in calc-poc's history:

   ```
   git -C <calc-poc> branch --list "heal/*"
   git -C <calc-poc> log --oneline --all -3
   ```

6. **Stop the healer** with Ctrl+C in terminal 1, then confirm port 5000 is free.

### What to expect

- **Valid key:** the healer should fix the divide-by-zero error. The calc code marks that bug
  "INTENTIONAL BUG ... Do not fix." The model may refuse. If it does, the event log shows
  `rejected` or `gate_failed`, and the app keeps running the old code. That is the intended
  behaviour under the rules.
- **Invalid key:** `attempt_error` with `401` three times, then `incident_escalated`. The app
  keeps running the old code.
- **The `sub` bug never triggers a healing run.** It returns a wrong number without an error,
  so nothing in the log matches.
- **Only the healer's copy changes.** Your calc-poc working files stay the same.
