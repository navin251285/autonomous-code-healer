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
- It never changes tests, `conftest.py`, `.env` files, keys, or `.git/`.
- Each change touches at most `max_files` files and `max_lines` lines.
- A change is applied only if the test suite runs and adds no new failing test. Failures that
  already existed before the change are allowed.
- The healed commit is deployed to a live checkout, the app is restarted, and it must stay
  healthy and error-free for `verify_window_s`. Otherwise it is rolled back.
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
- Verified against the calc app: detection of the divide-by-zero error, incident opened, and
  three attempts, each failing on the model call with `401 invalid x-api-key`. The model
  call needs a valid key in the target's env file. The app stayed up throughout.
- Not built yet: requirements from GitHub issues, a Cloud Run deployer, replay checks against
  recorded data, and a human review queue for risky changes.

## Adding another app

See [docs/ONBOARDING.md](docs/ONBOARDING.md) and `targets/template.toml`. Always run the
pre-flight check before the healer runs on a new target:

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
