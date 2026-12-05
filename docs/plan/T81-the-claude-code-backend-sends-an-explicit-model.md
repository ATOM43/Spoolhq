### T81 · The Claude Code backend sends an explicit model

Stop SpoolHQ's Claude Code launch from falling back to a model the account cannot use, and from reading that refusal as a month-long usage-limit pause. *Depends on: T27 · 2.5 h*

- The adapter always passes `--model`: the role's model, else `agents.backends.claude-code-cli.model`; with neither, the attempt ends as an error before the CLI starts, naming that field. No fallback to the CLI's default.
- A rejected `rate_limit_event` carrying an `errorCode` (`credits_required`, or any future code) is outcome `error`, naming the refused model and the model setting. A real window limit still pauses.
- A failed result is a usage limit only on a positive signal (its text, or a 429 after a limit signal; with no result, a limit signal as the stream's last word), never because a limit was seen earlier in the run.
- `usage_limited` results carry the exit code and stderr, as errors do.
- `limits.max_usage_pause_h` (default 24): a usage limit resetting further out blocks the ticket, naming the reset time.
- The contract suite gets a recorded `credits_required` case that fails without the fix; `test_real_run.py` stays opt-in.
- Record `--max-turns` missing from `claude --help` on 2.1.336 as a decision to watch; no change to it.
- Out of scope: other backends, the merge policy, the gates, the model picker (T82), and whether Claude Code is a supported backend again.

Done when:

- [ ] An explicit model is always sent, and a missing one refuses the attempt naming the field
- [ ] `credits_required` classifies as ERROR with a message naming the model
- [ ] A genuine window limit still pauses
- [ ] The catch-all no longer swallows unrelated failures
- [ ] USAGE_LIMITED carries exit code and stderr
- [ ] A pause beyond the cap blocks instead of waiting
- [ ] The contract suite contains a case that fails without this fix, verified by reverting
- [ ] A real ticket runs end to end on the Claude Code backend in a scratch repo
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

`ClaudeCliRunner.run` resolves the model (role, then `agents.backends.claude-code-cli.model`) and, with none, returns outcome `error` without starting the CLI: "No model is set for claude-code-cli: set agents.backends.claude-code-cli.model (or the role's agents.<role>.model) in project.yaml…". `build_argv` keeps its optional `model`, because the Agent SDK backend shares it and is out of scope; that backend still strips settings without requiring a model (decision 550 notes it). `ClaudeStreamParser` reads `rate_limit_info.errorCode`: a rejected event with any code is a refusal, reported as "Claude Code refused the model <model> (<code>): <result text>. This account cannot use it; set agents.backends.claude-code-cli.model (or the role's model) in project.yaml…". The catch-all is gone: a failed result is `usage_limited` on its `usage limit` text or a 429 after a limit signal; without a result, only when a limit signal was the last message. The shared `Session` now attaches `usage limit (exit N)` plus stderr to `usage_limited` results, so Codex's carry them too. `limits.max_usage_pause_h` (1–720, default 24) is checked in `agent_stopped` against the run loop's clock (new `RunContext.clock`); a later reset blocks the ticket with the reset time in UTC.

Tests: the command line names the model; no model refuses and never starts the fake CLI; the recorded `credits_required.jsonl` (built from the 2026-12-03 diagnosis, CLI 2.1.336) is an error naming `claude-fable-5-2`; window limits (recorded and in the run loop) still pause; an earlier rejected event or assistant `rate_limit` followed by an unrelated failure, or by more work and no result, is an error; `usage_limited` carries exit code and stderr; a reset 49 h out blocks at the default cap and pauses at 72 h. Contract suite: two new Claude cases. Reverting only the refusal fails `test_claude_code_never_starts_without_a_model`; reverting `claude_stream.py` and `claude_cli.py` to HEAD fails three cases (that one plus `test_a_refused_model_is_an_error_not_a_pause` for the CLI and the fake runner).

Live, Claude Code 2.1.337 with `model: sonnet`: `tests/services/runloop/test_real_run.py` ran a ticket end to end in a scratch repo (implement, gates, review `needs_human`, merged, done). That test was already broken before T81 (it assigned role strings, refused since decision 425) and now builds `Agents` from a mapping. `tests/services/agents/test_real_run.py` now completes and writes the file, but fails its last checks: the model first tried `printf > hello.txt` in Bash, which was denied, so it saw two denials where the test expects exactly one. That is model behaviour, not this bug. The opt-in real tests pin the `sonnet` alias, as `test_real_commands.py` already did. Decisions 550–554.

**Follow-up (2026-12-05): every adapter names its model.** `CodexCliRunner` and `AgentSdkRunner` now refuse a run with no role or backend model, as Claude Code does, with the shared message `model.no_model(backend)` naming `agents.backends.<backend>.model`; neither CLI starts. A rejected `rate_limit_event` is an entitlement error only for a code in `ENTITLEMENT_CODES` (`credits_required`); an unknown code pauses as before and logs a warning naming the code. `tests/services/agents/test_real_run.py` asserts that at least one command was denied, that every denial is a Bash command outside the allowlist, and that the run completed and wrote the file; it passes live on Claude Code with `sonnet`. Test helpers for the fake Codex and SDK CLIs now pass a model; the real Codex tests read theirs from `SPOOLHQ_CODEX_MODEL` and skip without it. New tests: each adapter's argv carries `--model`, each refuses without one and never starts its CLI, a known code is an error, an unknown code pauses and is logged. Decisions 555–558.
