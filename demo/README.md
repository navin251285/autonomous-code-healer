# Live demo: calc-poc with the code healer

The demo starts calc-poc and the healer, sends normal traffic, then sends one request that
triggers a fault. The healer detects it, proposes a fix, runs the test gate, deploys the fix,
commits it to git, and re-checks the app. Everything is visible on the healer dashboard.

## Run it

```
cd /home/jupyter/code-healer
python demo/run_demo.py --dry-run     # prints the plan and the monitoring map; changes nothing
python demo/run_demo.py               # runs the demo
```

Run as the `jupyter` user, which owns calc-poc.

Options: `--traffic-seconds 30` (normal traffic before the fault), `--max-wait 240`.

Before running, make sure:

- Ports 5000 and 8801 are free.
- `/home/jupyter/calc-poc/.env` has a valid `ANTHROPIC_API_KEY`.
- calc-poc has no uncommitted changes, and `demo-live` does not exist yet.

The demo creates a branch `demo-live` in calc-poc with one fault, and it switches calc-poc to
that branch for the run. At the end it switches back to `main`. Nothing is pushed.

Model budget: at most 3 model calls per run. Each fix costs one call, about 11k input tokens.

## What is monitored

| Component | What is watched | Where it is shown |
|---|---|---|
| calc-poc app | `GET /health` (liveness) | healer `status.json`, dashboard |
| calc-poc app | `app.log` for `Traceback` and `Exception on` | `detected` event |
| Healer, per fix | test gate: `pytest -q` on the patched copy | `gate_passed` / `gate_failed` events |
| Healer, after deploy | app answers `/health` and logs no new errors during the verify window | `promoted` / `rollback` events |
| Healer, after deploy | the request that failed is sent again and must not return 5xx | `replayed` event |
| Healer, per model call | input and output tokens | `model_usage` event |
| Git | each fix is committed to a `heal/...` branch | `proposed` event, `git log` |

## Endpoints

App (port 5000):

| Endpoint | Purpose |
|---|---|
| `GET /health` | liveness; the healer's health check |
| `GET /status` | app version |
| `GET /config` | dashboard refresh interval |
| `GET /calc?a=&b=&op=add\|sub\|mul\|div` | calculator. `sub` and `div` have known defects |
| `GET /history` | transaction history. The demo fault is here |

Healer dashboard (port 8801):

| Endpoint | Purpose |
|---|---|
| `GET /` | live page, refreshes automatically |
| `GET /api/status` | current state: app running, healthy, paused, current commit |
| `GET /api/events` | newest 300 events, in order |

## Viewing the dashboard from another machine

The dashboard listens on `127.0.0.1` only. From your own computer, open an SSH tunnel:

```
ssh -L 8801:127.0.0.1:8801 <user>@<this-host>
```

Then open http://127.0.0.1:8801/ in your browser.

## Expected sequence in the event log

`started` → `detected` → `incident_opened` → `model_usage` → `proposed` → `gate_passed` →
`replayed` → `promoted` → `incident_resolved`

If the model refuses or the fix fails the gate, you'll see `rejected` or `gate_failed` instead.
If the re-sent request still fails, you'll see `replayed` with `"ok": false` and a `rollback`.
In every case the app keeps running the last good version.
