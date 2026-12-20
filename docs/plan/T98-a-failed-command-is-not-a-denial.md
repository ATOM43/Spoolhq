### T98 · A failed command is not a denial

Only a backend's structured refusal is a denial: a command that failed is a failure with its exit code and output, the retry prompt stops telling the agent that failed commands stay denied, and the commands a sandbox without network can't run aren't offered. *Depends on: T71 · 2.5 h*

- Only a structured signal is a denial: remove `SANDBOX_DENIAL_RE` and its use from `codex_stream.py`. A backend that reports no refusal in a field produces no denials; a failed command is a failure, with its exit code and output. Record a decision extending decision 661 to denials, naming the field Claude Code's refusals are read from; no classifying by another tool's prose anywhere. Regression test: the `secret-tool: Could not connect: Operation not permitted` line as a failing command's first output line is a failure.
- The retry prompt: for a backend with structured denials, list the genuinely denied commands and say they stay denied; otherwise list the commands that failed in the previous attempt with their exit code and a bounded excerpt of their output, and say nothing about denial. Supersede decision 626's wording with the reason.
- With no network in the agent's sandbox, leave `smoke` and `start` out of the commands the implementer is told it may run and say SpoolHQ runs the smoke check itself; decided from the sandbox's network setting.
- The attempt summary shows how many commands failed and how many were genuinely denied, with the command names, as icon and label; a denial is distinct from a failure in the summary and the transcript, and `spool runs show` prints the same. The transcript's "Denied by policy" row appears only for a real denial.
- Re-score the dogfood project's recorded "denials" under the new rule.
- Out of scope: the sandbox's network policy, the dependency path (T97), the no-progress stop and the attempt cap, what the gates run, and any text matcher.

Done when:

- [x] No denial is ever classified from command output; `SANDBOX_DENIAL_RE` and its use are gone
- [x] The `secret-tool` line as a first output line classifies as a failure, asserted by name
- [x] Claude Code's structured denials still work, reading a named field
- [x] The retry prompt never claims a command stays denied unless the backend enforces that, and otherwise reports failures with exit codes and output
- [x] Decision 626's wording is superseded with the reason
- [x] With network disabled, the agent is not told to run `smoke` or `start`, decided from the sandbox setting
- [x] Failures and genuine denials are counted separately in the attempt summary, `spool runs show` and the transcript
- [x] The dogfood history is re-scored and reported
- [x] Plan.md, the T98 file and the totals are updated
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-20.** `codex_stream.py` no longer has `SANDBOX_DENIAL_RE` or any denial path: a completed `command_execution` becomes a `ToolResult` with its output, `is_error` and the `exit_code` field, and `RunResult.denials` is always empty for Codex. Claude Code's denials are unchanged, read from the `system` message with `subtype: "permission_denied"` and the result's `permission_denials` list (decision 678).

`runloop/commands.py` reads an attempt's events into `{"failed": [...], "denied": [...]}`: a `Bash`/`command_execution` call whose result is an error is a failure (once per command, latest run, at most 10, exit code when sent, last 1,500 characters of output, cut marked); a call that was also denied counts only as denied. The record is stored on the attempt as `commands` (schema 16), served on `AttemptView.commands` without the output, printed by `spool runs show` under "Agent commands", and shown in the Run tab's attempt summary as "N commands failed" (muted `CircleX`) apart from "N commands denied" (red `ShieldX`), with the command names. The transcript's failed tool row says "Failed (exit N)"; "Denied by policy" still comes only from `agent.denied`.

The retry prompt lists failed commands with exit code and fenced output; the "will stay denied" line appears only for structured denials (decision 679, superseding 626's wording). With no network in the sandbox (`AgentPolicy.has_network`), `smoke` is left out of the Commands list and the prompt says SpoolHQ runs the smoke check itself (decision 680); `start` was already left out. Decision 681 records the display.

**Re-score** of `sim-dashboard-detailed-local`'s recorded events: 48 "denials" in 36 attempts, all `codex-cli`; under the new rule 0 are denials and 48 are failures. Of those, 34 were `just smoke` failing with EPERM when listening (a real sandbox block, now not offered), and 14 were ordinary failures: `just lint` ×6, `just test` ×5 (one killed with exit 130), `just format-check` ×1 and `git show` ×1 (a mistyped path, output replaced by Codex's own "Command denied by sandbox"). `sim-dashboard` adds 39 more, all failing `just lint`: 0 genuine.

Left for later: Codex's sandbox config is always `network={enabled=false}` and doesn't read `network_domains`; the usage-limit, model-refused and git config-lock checks still match tool prose (see the report).
