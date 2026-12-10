# Healer to-do list

Goal: the healer detects any kind of failure in any app, not only a failed heartbeat, and
gives the model the evidence it needs to fix it.

| # | Item | Status |
|---|------|--------|
| 1 | Crash details: record the exit code or signal, and send the last Python traceback (not only the last 30 log lines) | done |
| 2 | Active probes in the target file (`probes = [...]`): a 5xx response or no answer opens an incident | done (probe incident tested with a real HTTP 500 and zero model calls; not yet run against the live app) |
| 3 | Scheduled test run on the live commit; open an incident only for failures not in `known_failures` | detection validated live; repair validated once (a malformed diff failed three attempts on an earlier run, see 11) |
| 11 | Malformed model diffs (`corrupt patch`): `git apply --recount` now tolerates wrong hunk counts; failed diffs are recorded as `diff_head`. Not reproduced live since | partly done (recount applied; diff head recorded on failure; not reproduced live since) |
| 12 | Daily model budget is counted per state folder, so a new state folder resets it; count across all runs | done (shared budget file, seeded with today's 16 calls) |
| 4 | Error context for the model: the failing request, its response, and the traceback | done (request and traceback from the log; response body is not logged) |
| 5 | Apps with no HTTP endpoint: health check by command or by process status | done (worker app with no HTTP endpoint, zero model calls) |
| 13 | Crash loops: the app restarts at once and crashes again. Back off restarts and stop after N crashes | done (live: 3 restarts, then crash_loop; restart the healer to try again) |
| 14 | If the state folder is deleted, the stale git worktree blocks restart; prune worktrees on start | done (worktree prune on start; tested after deleting the live folder) |
| 6 | Test output adapters for Jest and `go test`, so the target only names the runner | done (Jest and go test failure patterns tested on sample output; not run against a real Jest or Go project) |
| 7 | Automatic baseline from a known-good commit, instead of a hand-written `known_failures` list | done (baseline is the newest passing commit in the last 10 first-parent commits; tested on a real git history) |
| 8 | Choose the files sent to the model from the files named in the traceback | done (files named by full path or file name in the traceback are sent first) |
| 9 | Notifications when an incident opens or escalates | done (notify_cmd receives each incident event as JSON; tested with a local command, not with email or chat) |
| 10 | Review queue for risky changes before they are promoted | done (review_paths holds a passing fix on its heal/ branch and escalates; no review UI, the event log and branch are the queue) |
