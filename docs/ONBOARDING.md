# Onboarding a new app

The healer works with any git-based app that meets the prerequisites below, in any language.
You only write a target file. No healer code changes are needed. Every setting is described in
[CONFIGURATION.md](CONFIGURATION.md).

## Prerequisites (the app must have these)

1. A git repository with at least one commit. The healer runs the last commit.
2. A start command that runs without prompts and stays in the foreground.
3. A way to tell it is up: an HTTP health URL, a health command, or just a running process.
4. A test command that exits with 0 when everything passes. Any runner works. The tests are the
   safety gate, so they should cover the behaviour you care about.
5. Errors visible in the app's output (stdout or stderr), in any format you can match with a regex.
6. Dependencies installable by one command, if any (`setup_cmd`).

## Steps

1. Copy `targets/template.toml` to a file of your own, outside the app's repo, and fill it in.
2. Put `ANTHROPIC_API_KEY=...` in an env file outside the repo, and point `env_file` at it.
3. Run the pre-flight check:

   ```
   python -m healer check <target>
   ```

   Every line must be `OK`. The check runs setup, records the baseline test failures, starts
   the app in a throwaway checkout, and checks its health. It leaves nothing behind in your repo.
4. Start the healer:

   ```
   python -m healer run <target>
   ```

5. Open the dashboard at `http://127.0.0.1:<dashboard_port>/`.
6. Prove it works: send a request that you know fails, and watch `<state_dir>/events.jsonl`. A
   successful repair ends with `replayed` (`"ok": true`), `promoted` and `incident_resolved`.

## Choosing the settings

**Test runner**

| Runner | Setting |
|---|---|
| pytest | default |
| unittest | `failure_pattern = '^(?:FAIL\|ERROR): (\S+) \('` |
| Jest | `test_format = "jest"` |
| go test | `test_format = "go"` |
| node:test | `failure_pattern = '^not ok \d+ - (.+)$'` with `--test-reporter=tap` |
| Prints no test names | `failure_pattern = '(?!)'`. The exit code decides |

**Logs**

| App writes | `error_patterns` | `access_log_pattern` |
|---|---|---|
| Python tracebacks, Flask or Django access log | `["Traceback", "Exception on"]` | default |
| JSON lines | `['"level":"error"']` | `'"method":"(?P<method>\w+)","url":"(?P<path>[^"]+)","status":(?P<status>\d+)'` |
| Java or Node stack traces, nginx-style access log | `["Exception", "Error:"]` | default |

**Other**

| Your app | Set |
|---|---|
| Already has failing tests you accept | `known_failures = ["<test id>", ...]`, or rely on `auto_baseline` |
| Reads `.env` at runtime | `copy_into_live = [".env"]` |
| Several services in one repo | One target per service, each with its own `state_dir`, port, `dashboard_port`, `test_cmd` for its folder and `allowed_paths = ["<folder>/*"]` |
| Code a human must review before deploy | `review_paths = ["auth/*"]` |

## Example: a Node.js app with JSON logs

From the calc-node test app: no framework, `node:test`, and logs
like `{"level":"error","method":"GET","url":"/calc?a=1&b=2&op=pow","err":"TypeError: ..."}`.

```toml
name = "calc-node"
repo = "/home/jupyter/calc-node"
state_dir = "/home/jupyter/calc-node-state/calc-node"
start_cmd = ["/usr/local/bin/node", "server.js"]
health_url = "http://127.0.0.1:5300/health"
test_cmd = ["/usr/local/bin/node", "--test", "--test-reporter=tap", "test/*.test.js"]
failure_pattern = '^not ok \d+ - (.+)$'
known_failures = ["unknown op is a client error", "missing number is a client error"]
error_patterns = ['"level":"error"']
access_log_pattern = '"method":"(?P<method>\w+)","url":"(?P<path>[^"]+)","status":(?P<status>\d+)'
env_file = "/home/jupyter/calc-node/.env"
dashboard_port = 8820

[env]
PORT = "5300"
```

Live result: a request with an unknown operation crashed with a `TypeError` and HTTP 500. The
healer read the JSON error line, sent `calc.js` and the tests (read-only) to the model, gated
the fix on `node --test`, deployed it, re-sent the request (HTTP 400) and restarted the app.

## What the healer will not do

- Edit tests, or files matching `denied_paths`.
- Change data, migrations or secrets, or send secrets to the model.
- Merge anything. Healed code lives on `heal/*` branches in your repo. It pushes those branches
  only when `auto_push = true`.

## Verified so far

| App | Stack | Result |
|---|---|---|
| calc-poc | Python, Flask, pytest | Errors from live requests fixed, verified by re-sending the request; external kill restarted |
| calc-micro | Three Flask services, one healer each | Three bugs in three services fixed in parallel, each by its own healer |
| calc-node | Node.js, JSON logs, node:test | Two `TypeError` crashes fixed in one change; external kill restarted |
| jest-app, go-app | Node.js with Jest, Go with go test | Test failures detected, repaired and deployed |
| shop fixture | Python with pytest, unittest, or exit code only | End-to-end tests in this repo |

Not verified yet: Java and other stacks, apps deployed outside a local process, and logs that
live outside the app's output. Run `check` on a new app before trusting it.
