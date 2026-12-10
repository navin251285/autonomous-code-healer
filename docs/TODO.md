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
