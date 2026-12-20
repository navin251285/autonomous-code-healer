# How to test the healer

This guide is for a manual test session. It assumes the setup in this repo and the
machine it was built on. Run every command as the `jupyter` user, because that user owns the
app repos and the state folders.

Each test below says what it costs. The healer counts model calls, not dollars, so note the
call count before and after each test.

---

## 0. Before you start

**a. Model key.** The key must be in `/home/jupyter/calc-poc/.env` as `ANTHROPIC_API_KEY=...`.
Do not print it. Check that it is set:

```
grep -c '^ANTHROPIC_API_KEY=' /home/jupyter/calc-poc/.env    # expect 1
```

**b. Today's model-call count.** The healer keeps one shared count per UTC day:

```
cat ~/.local/state/code-healer/model_calls.json
```

It is a day key and a count, for example `{"2026-12-10": 42}`. The count is shared by all
targets. Tomorrow starts at 0 because the day changes at UTC midnight.

**c. Ports must be free.** Nothing should listen on 5000, 5100 to 5102, 5199, 5200, 5300, 8801 to 8809, 8811 to 8813 or 8820:

```
ss -ltn | grep -E ":(5000|510[0-2]|5199|5200|5300|880[0-9]|881[1-3]|8820) " || echo "free"
```

**d. No healer or app running.**

```
pgrep -fa "healer run|app.py|server.js|worker.py" | grep -v pgrep || echo "none"
```

**e. GitHub login** (only needed for auto-push, which is on for calc-poc):

```
gh auth status
```

**f. Clean repos.** Each app repo should show no uncommitted changes:

```
cd /home/jupyter/calc-poc && git status --short | grep -v ipynb    # expect no output
```

---

## 1. Unit tests (free, no model calls)

```
cd /home/jupyter/code-healer
/opt/micromamba/bin/python -m pytest -q -p no:cacheprovider
```

**Expected:** `112 passed` (about 60 seconds). Any failure means stop and report it.

---

## 2. Pre-flight check on calc-poc (free, no model calls)

```
cd /home/jupyter/code-healer
GIT_CONFIG_COUNT=0 HOME=/home/jupyter /opt/micromamba/bin/python -m healer check targets/calc-poc.toml
```

**Expected:** every line is `OK` and the last line is `ready`. The baseline line should list
`test_div_by_zero` and `test_sub`. Those two tests are known to fail in calc-poc.

---

## 3. Test A: a real crash is detected, fixed, and deployed (1 model call)

This tests the core loop on calc-poc. calc-poc `main` has a real divide-by-zero bug, so you
don't need to break anything.

**Step 1: start the healer** (terminal 1, leave it running):

```
cd /home/jupyter/code-healer
/opt/micromamba/bin/python -m healer run targets/calc-poc.toml
```

It starts its own copy of calc-poc on port 5000 and the dashboard on 8801.

**Step 2: check that the app is up** (terminal 2):

```
curl -s http://127.0.0.1:5000/health          # {"status":"ok"}
curl -s http://127.0.0.1:8801/api/status      # app: "up"
```

**Step 3: trigger the bug:**

```
curl -s -i "http://127.0.0.1:5000/calc?a=1&b=0&op=div" | head -1     # HTTP/1.1 500
```

**Step 4: wait about 20 seconds, then read the event log:**

```
tail -n 20 /home/jupyter/state/calc-poc/events.jsonl
```

**Expected events, in order:** `detected`, `incident_opened`, `model_usage`, `proposed`,
(`pushed`), `gate_passed`, `replayed`, `promoted`, `incident_resolved`. The `replayed` event
shows the failing request sent again after the deploy: `"request": "GET /calc?a=1&b=0&op=div"`,
`"status": 400`, `"ok": true`.

**Step 5: check the fix:**

```
curl -s -i "http://127.0.0.1:5000/calc?a=1&b=0&op=div" | head -1     # HTTP/1.1 400 now
```

**Step 6: check git** (the healed commit is on a branch, not on `main`):

```
cd /home/jupyter/calc-poc
git branch --list 'heal/*' | tail -n 3
git log --oneline -1 $(git branch --list 'heal/*' | tail -n 1 | tr -d ' *')
git branch --show-current                  # still "main"
```

**Step 7: check GitHub.** The branch is pushed automatically (`auto_push = true`). In the
`pushed` event, the `detail` field should mention the branch.

**Step 8: stop the healer** (terminal 1): press Ctrl+C.
Then confirm port 5000 is free. **Stop the healer before any app process.** If you kill the app
first, the healer restarts it (no model call), so it keeps coming back.

---

## 4. Test B: a silent wrong answer is caught by the scheduled test run (1 to 3 model calls)

No error is logged for this bug. Only the test run can catch it. Use the todo app.

**Setup** (once): the todo app repo is at `/home/jupyter/todo-app` and has a branch
`silent-20261210-150257` with the fault. Check it:

```
cd /home/jupyter/todo-app
git branch --list 'silent-*'
git checkout -q silent-20261210-150257
git log --oneline -1         # 278de4a "Test fault: update inverts the done flag"
```

**Run:** copy the target file, then edit its `state_dir` line to a new folder name, so the run
starts fresh. The copy is `/home/jupyter/state/todo-item11.toml`, and its `test_every_s` runs the
tests every 10 seconds.

```
cp /home/jupyter/state/todo-item11.toml /home/jupyter/state/todo-test-b.toml
nano /home/jupyter/state/todo-test-b.toml        # change state_dir to ".../todo-test-b-<today>"
cd /home/jupyter/code-healer
/opt/micromamba/bin/python -m healer run /home/jupyter/state/todo-test-b.toml
```

**Expected:** `test_run` with `new_failures: ["...test_update_marks_done"]`, then
`incident_opened`, `model_usage`, `gate_passed`, `promoted`, `incident_resolved` within about 15 seconds.

**Check:** the fixed endpoint. Stop with Ctrl+C.

**Reset afterwards:** `cd /home/jupyter/todo-app && git checkout -q main`.

---

## 5. Test C: a probe catches a 500 with no log line (0 model calls)

This test uses a target with a model cap of 0, so the healer detects the problem but makes no
model call.

Use the calc app. Its `/boom`-style route is not in calc-poc, so this test uses the Jest app,
which has a `/boom` route on the `probe-fault-...` branch:

```
cd /home/jupyter/jest-app
git branch --list 'probe-fault-*'
git checkout -q $(git branch --list 'probe-fault-*' | tail -n 1 | tr -d ' *')
```

Copy `/home/jupyter/state/jest-probe.toml` to a new file, change its `state_dir` line to a new
folder name, then run it:

```
cp /home/jupyter/state/jest-probe.toml /home/jupyter/state/jest-probe-test.toml
nano /home/jupyter/state/jest-probe-test.toml     # change state_dir
cd /home/jupyter/code-healer
/opt/micromamba/bin/python -m healer run /home/jupyter/state/jest-probe-test.toml
```

Then, in a second terminal:

```
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:5200/boom      # 500
```

**Expected:** an `incident_opened` with `incident_kind: "probe"` and summary
`GET /boom returned 500`, followed by `incident_escalated` with the reason
`daily model budget reached`. No `model_usage` event appears.

**Reset:** stop with Ctrl+C, then `cd /home/jupyter/jest-app && git checkout -q main`.

---

## 6. Test D: a risky fix is held for review (1 model call)

A fix that touches a path in `review_paths` must not be deployed. It stays on its `heal/`
branch and an event is written.

Use the Jest app, on `main`, which has the sum fault. Copy `/home/jupyter/state/jest-review.toml`
to a new file, change its `state_dir` line to a new folder name, then run it:

```
cp /home/jupyter/state/jest-review.toml /home/jupyter/state/jest-review-test.toml
nano /home/jupyter/state/jest-review-test.toml     # change state_dir
cd /home/jupyter/code-healer
/opt/micromamba/bin/python -m healer run /home/jupyter/state/jest-review-test.toml
```

Wait about 20 seconds.

**Expected:** `review_required`, then `incident_escalated` with `reason: "held for review"`. The
live app is still broken (`curl "http://127.0.0.1:5200/sum?a=2&b=3"` returns -1, not 5). A
`heal/...` branch exists in `/home/jupyter/jest-app`. A notification with `incident_held` is in
`/home/jupyter/state/notifications.log`.

**Stop with Ctrl+C.** Check that the app stopped too. Ctrl+C is the right way to stop.

---

## 7. Test E: a worker with no HTTP endpoint and crash backoff (0 model calls)

The worker is at `/home/jupyter/worker-app`. It crashes when the file
`/home/jupyter/state/worker-fault` exists.

**Start:**

```
/opt/micromamba/bin/python -m healer run /home/jupyter/state/worker2.toml
```

(This target has `max_model_calls_per_day = 0`, so no model call is made.)

**Trigger the crash:** in a second terminal:

```
touch /home/jupyter/state/worker-fault
```

**Expected:** `incident_opened` with `incident_kind: "crash"` and `exit code 1`. The app restarts
with increasing gaps of 2, 4 and 8 seconds. After 3 crashes you should see `crash_loop` and the
healer stops restarting. The worker stays down.

**Reset:** stop with Ctrl+C, then `rm -f /home/jupyter/state/worker-fault`.

---

## 8. Test F: the whole cycle with the demo script (1 model call)

This is the demo. It creates a branch with a fault in the `/history` route, runs the healer,
sends normal traffic, triggers the fault, and cleans up.

```
cd /home/jupyter/code-healer
/opt/micromamba/bin/python demo/run_demo.py --traffic-seconds 30 --max-wait 240
```

It takes about 2 minutes. It leaves the calc-poc checkout on `main` at the end. Each run
creates a new branch `demo-live-<timestamp>`. The demo's target has auto-push on, so the heal
branch goes to GitHub.

Run `python demo/run_demo.py --dry-run` first to see the plan without changing anything.

---

## 9. Test G: an external kill is restarted without a code change (0 model calls)

A process killed from outside is not a code bug. The healer must restart it and not call the model.

Start the calc-poc healer as in Test A (step 1). In a second terminal:

```
cat ~/.local/state/code-healer/model_calls.json          # note the count
kill -9 $(pgrep -f "python app.py" | head -1)
sleep 10
curl -s http://127.0.0.1:5000/health                      # {"status":"ok"} again
tail -n 3 /home/jupyter/state/calc-poc/events.jsonl
cat ~/.local/state/code-healer/model_calls.json          # same count
```

**Expected:** a `restarted` event with the reason `killed by signal 9 with no traceback;
restarted without a code change`. No `incident_opened`, no `model_usage`, and the model-call
count is unchanged. Stop the healer with Ctrl+C.

---

## 10. Test H: a Node.js app with JSON logs (1 model call)

This shows the healer on another stack and log format. calc-node is a Node.js app with no
dependencies. It writes JSON lines and has two hidden bugs that crash with a `TypeError`.

```
cd /home/jupyter/code-healer
/opt/micromamba/bin/python -m healer check /home/jupyter/calc-node-state/calc-node.toml   # ready
/opt/micromamba/bin/python -m healer run /home/jupyter/calc-node-state/calc-node.toml
```

In a second terminal:

```
curl -s -w " %{http_code}\n" "http://127.0.0.1:5300/calc?a=1&b=2&op=pow"    # internal error 500
sleep 20
curl -s -w " %{http_code}\n" "http://127.0.0.1:5300/calc?a=1&b=2&op=pow"    # unknown op: pow 400
curl -s -w " %{http_code}\n" "http://127.0.0.1:5300/calc?a=1&op=add"        # b must be a number 400
tail -n 8 /home/jupyter/calc-node-state/calc-node/events.jsonl
```

**Expected:** `incident_opened` with the JSON error line as its summary, then `proposed`
(`calc.js`), `gate_passed`, `replayed` (`GET /calc?a=1&b=2&op=pow`, status 400, ok), `promoted`
and `incident_resolved`. The model also sees the tests (read-only), so the fix usually covers
the missing-number bug too. Then all tests pass on the live version:

```
cd /home/jupyter/calc-node-state/calc-node/live && node --test --test-reporter=tap "test/*.test.js" | tail -n 8
```

Stop with Ctrl+C. To run it again from the start, delete
`/home/jupyter/calc-node-state/calc-node` and the `heal/*` branches in `/home/jupyter/calc-node`.

---

## 11. Test I: three microservices, one healer each (3 model calls)

calc-micro splits the calculator into a gateway, a calc service and a history service. Each
has its own healer and one hidden bug, and a console UI on port 5199 shows them live.

```
cd /home/jupyter/calc-micro
demo/reset.sh        # back to the original bugs
demo/start.sh        # 3 healers (each starts its service) and the console
```

Open the console (on Workbench: your notebook URL with `/proxy/5199/` in place of `/lab/...`)
and click the three bug buttons: **1 ÷ 0**, **Empty input** and **Show all history**.

**Expected:** each failing service turns *Healing*, then *Up* with a new version. The feed
shows detected → fix proposed → tests pass → re-sent the request (fixed) → deployed → resolved
for each one, and only the failing service changes. **Kill** on any service restarts it on the
same version. Stop with `demo/stop.sh`. The calc-micro README has the full demo script.

---

## 12. Watching the dashboard

The dashboard runs only while the healer runs. It is at `http://127.0.0.1:8801/` on the
machine. To see it from your own computer, open an SSH tunnel in a separate terminal on
your computer:

```
ssh -L 8801:127.0.0.1:8801 <your-user>@<this-host>
```

Then open `http://127.0.0.1:8801/` in your browser. The APIs are:

- `http://127.0.0.1:8801/api/status`: app state and the current commit
- `http://127.0.0.1:8801/api/events`: the latest 300 events

---

## 13. Stopping and cleaning up

1. **Stop the healer first** (Ctrl+C in its terminal). It stops its own app.
2. Confirm nothing is left:

   ```
   pgrep -fa "healer run|app.py|server.js|worker.py|go run" | grep -v pgrep || echo "none"
   ss -ltn | grep -E ":(5000|5100|5200|5300|880[0-9]) " || echo "ports free"
   ```

3. If a state folder was deleted while a healer was running, prune the stale git worktrees
   (the healer does this on start, but you can do it by hand):

   ```
   git -C <repo> worktree prune
   ```

Do not delete state folders while a healer is using them.

---

## 14. What to report back

- The pass or fail result for each test, with the event kinds you saw
- The model-call count before and after (`model_calls.json`)
- Your dollar figure from the Anthropic console for the day
- Anything the healer did that you did not expect, with the event log lines

---

## Troubleshooting

| Problem | What to do |
|---|---|
| `401` in events, or `attempt_error` | The key in `.env` is wrong. Check it with step 0a. |
| `daily model budget reached` | The shared count reached the target's limit. Wait for the next UTC day, or raise `max_model_calls_per_day` in that target file. |
| `address already in use` at start | An app from an earlier run is still listening. Find it with `ss -ltnp` and stop it. Stop the healer first next time. |
| `is a missing but already registered worktree` | Run `git -C <repo> worktree prune`. |
| `held for review` | Expected for a fix touching a `review_paths` file. Look at the branch and merge it by hand if you approve. |
| `crash_loop` | The app crashed 5 times in a row. Fix the app, then restart the healer. |
| Dashboard does not load | The healer is not running, or the SSH tunnel is not open. |
| `git push` fails | Run `gh auth status` as `jupyter`. Log in again with `gh auth login` if needed. |
