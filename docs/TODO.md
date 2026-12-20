# Healer to-do list

Goal: the healer detects any kind of failure in any app, not only a failed heartbeat, and
gives the model the evidence it needs to fix it.

| # | Item | Status |
|---|------|--------|
| 1 | Crash details: record the exit code or signal, and send the last Python traceback (not only the last 30 log lines) | done |
| 2 | Active probes in the target file (`probes = [...]`): a 5xx response or no answer opens an incident | done (live: GET /boom returned 500, probe incident opened and escalated with zero model calls) |
| 3 | Scheduled test run on the live commit; open an incident only for failures not in `known_failures` | done (live: scheduled test run found silent faults on Python and Node; repairs deployed) |
| 11 | Malformed model diffs (`corrupt patch`) | done. Cause found: model diffs have blank context lines without their leading space and wrong hunk counts. Fixed by normalising blank context lines and applying with `--recount`. Before: 3 of 6 real replies failed on the todo fault. After: 6 of 6 on the same replies, and 3 of 3 live repairs on the first attempt |
| 12 | Daily model budget is counted per state folder, so a new state folder resets it; count across all runs | done (shared budget file) |
| 4 | Error context for the model: the failing request, its response, and the traceback | done (request and traceback from the log; response body not logged) |
| 5 | Apps with no HTTP endpoint: health check by command or by process status | done (live: worker with no HTTP endpoint, crash detected with exit code, zero model calls) |
| 13 | Crash loops: the app restarts at once and crashes again. Back off restarts and stop after N crashes | done (live: 3 restarts, then crash_loop) |
| 14 | If the state folder is deleted, the stale git worktree blocks restart; prune worktrees on start | done (prune on start; tested after deleting the live folder) |
| 6 | Test output adapters for Jest and `go test`, so the target only names the runner | done (live: Jest and go test both detected, repaired and deployed; go repair in one model call) |
| 7 | Automatic baseline from a known-good commit, instead of a hand-written `known_failures` list | done (live: Jest app baseline came from the newest passing commit) |
| 8 | Choose the files sent to the model from the files named in the traceback | done (traceback paths first; default file types now include Go, Java, Rust, TypeScript and more) |
| 9 | Notifications when an incident opens or escalates | done (live: incident_opened, incident_escalated, incident_resolved and incident_held all delivered) |
| 10 | Review queue for risky changes before they are promoted | done (live: a passing fix touching server.js was held on its branch and not deployed) |
| 15 | A fix that passes the tests but does not fix the failing request was kept. Re-send the failing GET/HEAD request after deploy; roll back if it still fails | done (live: calc-poc, calc-micro and calc-node fixes each confirmed by re-sending the request) |
| 16 | An external kill was sent to the model as a code crash, because a traceback from an earlier run was still in the log. Read only the current run's output; restart a signal kill with no traceback, without a model call | done (live: SIGKILL on calc-poc, calc-micro and calc-node services, restarted with no code change) |
| 17 | The re-sent request was the last 5xx in the log, which can belong to another request (a gateway's 502). Use the request line that follows the matched error | done (live: calc-micro gateway now re-sends its own failing request) |
| 18 | `healer check` left a `healer-check-*` branch in the repo on every run | done (detached worktree) |
| 19 | Re-sending only understood the common access-log format. Add `access_log_pattern` for any format, e.g. JSON lines | done (live: calc-node, Node.js with JSON logs) |
| 20 | The model never saw the tests, so a fix could pass the gate but not match the expected behaviour. Send tests read-only (`send_tests_to_model`) | done (live: calc-node fix matched the expected error messages; all tests pass) |

## Open

| Item | Why |
|------|-----|
| Deployer for Cloud Run or Kubernetes | Today the healer deploys by restarting a local process |
| Log sources other than the app's output, such as Cloud Logging | Cloud apps do not write to a local stdout the healer can read |
| Requirements from GitHub issues | Today requirements come from a folder of markdown files |
| Replay of recorded requests, including POST, against a copy of the data | Only GET/HEAD requests are re-sent today, so POST fixes are checked by tests and logs only |
| Prefer fixes that also make related known failures pass | The gate only requires no new failures, so a known failing test may stay failing |
