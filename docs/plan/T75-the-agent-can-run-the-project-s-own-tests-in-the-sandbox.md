### T75 · The agent can run the project's tests in its sandbox, and an interrupted command is reported as interrupted

When the implementer ran `just test` in its Codex sandbox, the backend suite stalled in `tests/test_comparison_api.py` during `TestClient` setup. The agent then interrupted it (exit 130) and reported its work unverified, while the test gate passed the same command in about 5 s. *Depends on: T55 · 5 h*

Scope (rewritten 2026-12-20; it replaces the first draft's contract-check, command-timeout and duplicate-command items, which are not done here):

- Reproduce the hang on demand in a copy, inside the implementer's sandbox profile and outside it, with both command lines recorded.
- Find what blocks with a trace, and fix that cause. The fix must not tell the agent to skip tests, raise a timeout or report a pass.
- Make "no network" checkable: an egress check at the start of every Codex implementer session that fails the run if anything gets out, or if the check can't run (macOS included).
- A command that exits above 128 is reported as interrupted by a signal after N seconds on SpoolHQ's clock, decided from the exit status and SpoolHQ's timer and never from output. SpoolHQ runs no command timer of its own.
- The retry prompt says an interrupted run did not finish and presents no result.
- The attempt summary (Run tab) and `spool runs show` list interrupted commands apart from failures.
- Re-score T10, T11, T12, T15 and T18 of the detailed-local dogfood run.

Done when:

- [x] The hang reproduces on demand, with the sandbox and non-sandbox command lines recorded
- [x] What blocks is identified with a stack or trace, not a theory
- [x] The cause is fixed (decision 694), and the guarantee it rests on is checked each session (695)
- [x] A command a signal ended is reported as interrupted, with its duration, decided from the exit status and SpoolHQ's timer (696)
- [x] The retry prompt says an interrupted run did not finish (697)
- [x] Interrupted commands appear separately in the attempt summary and `spool runs show` (697)
- [x] The five tickets are re-scored for wasted attempts, time and tokens
- [x] Plan.md, this file and the totals are updated
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-20 · T75 done** (decisions 694–697).

*Reproduced.* The repro ran in a clone of the managed repo under `/tmp`, with the profile SpoolHQ's own `build_argv` makes. Inside the sandbox, `codex sandbox -C <copy> -P spoolhq -c default_permissions="spoolhq" -c permissions.spoolhq={extends=":workspace",filesystem={…deny…,"<scratch>"="write"},network={enabled=false}} -- just test` (with `UV_OFFLINE=1 UV_FROZEN=1 UV_CACHE_DIR=<scratch>`) hung after the first test in `test_comparison_api.py`, every time; it was stopped at 60 s. The session itself is `codex exec --json --ephemeral --ignore-user-config --ignore-rules --strict-config --cd <worktree> --model … -c …the same profile… -`. Outside the sandbox, the gate's `just test` passed in 6.1 s.

*What blocks.* On the hung process, `/proc` showed the main thread in `futex` (TestClient waiting on its anyio portal) and the event-loop thread in `epoll_wait(…, -1)`. strace showed the loop's wakeup refused: `sendto(7, "\0", 1, 0, NULL, 0) = -1 EPERM`. Codex's network-off seccomp filter refuses `sendto` on every socket, a Unix socketpair included. asyncio's `_write_to_self` ignores that `OSError`, so the loop is never woken. A ten-line probe with no project code shows the same thing (`run_coroutine_threadsafe` hangs inside the sandbox and returns in 0.0 s outside). The network was never a blackhole: DNS, TCP and loopback bind were all refused at once. faulthandler printed nothing because nothing was slow in Python, only waiting on a lock. The cause is in Codex's Linux sandbox together with asyncio, not in the managed project.

*Fix.* On Linux, the implementer now gets `network={enabled=true}` plus `features.network_proxy=true`, chosen with the user: a private network namespace whose only way out is Codex's proxy, which allows no domain. Under it, `just test` passed in 4.2 s. That trades kernel enforcement for Codex's experimental userspace proxy, so every implementer session first runs `spool egress-probe` (DNS, direct TCP, HTTP through the proxy) in the same sandbox. The run fails if anything gets out or the check can't run. Probe output, before and after:

| check | `network={enabled=false}` (before) | proxy profile (after) |
| --- | --- | --- |
| DNS lookup of example.com | refused: `gaierror -3` | refused: `gaierror -3` |
| TCP connect to 1.1.1.1:443 | refused: `EPERM` | refused: `ENETUNREACH` |
| HTTP GET http://example.com/ | refused: name resolution | refused: `HTTP 403` from the proxy |
| asyncio cross-thread wake | **hangs** | 0.1 s |
| loopback bind and connect | `EPERM` | works, in the namespace's own loopback |

With the proxy flag dropped from a network-on profile, the check reported `the sandbox on linux let out:` all three. Host loopback services stay unreachable from the namespace. macOS is untested: its profile is unchanged, the check runs there and fails the run if it can't run.

*Re-score* (`state.db` events plus `transcript.jsonl`): 28 of the 41 attempts across T10 (5), T11 (7), T12 (5), T15 (3) and T18 (8) had at least one interrupted test run, 36 runs in all, every one `just test` or `pytest`. The 16 that SpoolHQ's events timed took 713 s, 45 s on average; at that average all 36 come to about 27 minutes. The 28 affected attempts used 13.1 M input tokens (11.8 M of them cached) and 79 k output tokens in total. That is an upper bound for the waste, since each attempt also did real work.

*Other commands that could hang the same way:* anything that wakes an asyncio loop from a second thread, such as the uvicorn-based `just smoke`, `start`, or anyio-based tools, under the old filter. Builds and installs don't (installs run outside the sandbox). Under the proxy, a test that calls a local HTTP server through `HTTP_PROXY` gets 403 because `NO_PROXY` is empty; `just smoke` still fails that way, and stays not offered (680).
