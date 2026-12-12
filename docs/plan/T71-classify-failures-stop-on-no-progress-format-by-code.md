### T71 · Classify a failure, fix the mechanical ones in code, stop when nothing improves

In dogfood run 2, eleven tickets took 43 attempts, and none of the 32 rejections concerned the product's behaviour. The run loop treated every failure the same way, so it now classifies each failure, repairs formatting in code, stops when two attempts fail the same way and tells a retry what failed. *Depends on: T13, T67 · 4 h*

- **Classify every failed attempt** from a closed list: `format`, `lint`, `test`, `coverage`, `file_size`, `secret_scan`, `test_guard`, `acceptance`, `review`, `agent_error`, `usage_limited`, `policy_denied`, `unknown`. The class is the first failing gate's in run order; the full list of what failed is recorded with it. It is stored on the attempt, returned by the API and shown in the Run tab and by `spool`.
- **Code repairs formatting, without spending an attempt.** For a `format` failure in a project that declares `format`: run that command through the exact-match path (token for token, as the acceptance gate does), re-run the gates and continue if they pass. At most one repair per attempt; it is recorded on the attempt with its command and changed files and shown in the transcript. With no `format` command, nothing is guessed.
- **Stop when nothing improves.** The fingerprint is the class plus the sorted failing identifiers (gate names, or the unmet "Done when" items for `review`). Two consecutive identical fingerprints stop the ticket for no progress, naming the repeated failure, without using the remaining budget. A repair doesn't reset the history.
- **A retry gets a focused prompt**: the attempt number out of the budget, the class, the failing output (cut to a stated length, marked) or the unmet items verbatim, the exact command for a `format` failure, and denied commands that will stay denied. Gate and reviewer text stay untrusted.
- **Fix the budget off-by-one**: a budget of N attempts runs at most N.
- Out of scope: the coverage ratchet's tolerance (T73), the reviewer's scope and verdict (T72), the gate vocabulary, gate order and the state machine's states, and any repair other than formatting.

Done when:

- [x] Every failed attempt carries a classification from the closed enum, plus the full list of what failed
- [x] A formatting-only failure in a project declaring `format` is repaired by code, costs no attempt, and is visible in the attempt record and the transcript
- [x] At most one repair per attempt, and a still-failing repair rejects normally
- [x] Two consecutive identical failures stop the ticket with `no_progress`, naming the repeated failure, without consuming the budget
- [x] A retry's prompt carries the classification, the attempt number, what failed, and the exact command for a format failure
- [x] Untrusted gate and reviewer text never reaches anything executable
- [x] A budget of N runs exactly N attempts
- [x] The Run tab and `spool` show classifications, repairs and a no-progress stop, as icon + label, with no dead end
- [x] Plan.md, the T71 file and the totals are updated
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-07.** The run loop classifies, repairs, stops on no progress, and caps a round's attempts (decisions 622–626).

- **Classes** (`runloop/failures.py`): `classify_gates`, `classify_review` and `classify_agent` give a `Failure`: the class, what failed in run order, and the fingerprint (class plus sorted identifiers). `reject()` stores it in the new `attempts.failure` column (schema 14), finishes the attempt, prints a `failed` phase line, and returns a `blocked` ending when a retry's fingerprint matches the previous attempt's. There is no format gate, so formatting is detected in the lint log by a formatter's message. Whichever message, the formatter's or the lint tool's, comes first in the log decides the class. Install and smoke failures are `unknown`.
- **Repair** (`runloop/repair.py`, `machine.repair_format`): `exact_command` matches `commands.format` against the declared commands with `command_refusal` and no prefixes. `run_format` runs it through `try_command` and reports the files it changed. The loop then commits them, re-runs the gates and records `attempts.repair`, an `attempt.repair` event, a `transcript.jsonl` line and a `repair` phase line.
- **No progress** is the existing `blocked` status with `failure.stop: no_progress`, since the ticket forbids new states. Attempts a person starts (initial, `pr_changes`) begin a fresh history, so unblocking is the way forward.
- **Budget** (`runloop/retries.py`, retry counting moved here from `machine.py`): the retry counters were right, but a conflict retry could make 1 + gate + review into one more. `drive` now refuses any retry past `1 + gate_retries + review_retries` per round, which is what the Run tab already showed as "of 6".
- **Prompt**: `PreviousAttempt` gains `attempt`, `budget`, `failure_class`, `format_command`, `lint_command` and `denied`, rendered as a "What failed, in short" list inside `<previous_attempt>`.
- **API, CLI, desktop**: `AttemptView.failure` (`kind`, `failed`, `fingerprint`, `stop`) and `.repair`; `spool runs show` has a FAILURE column (`format+repair`, `test(no_progress)`). The Run tab header shows `FailureBadge` (icon + label, plus No progress and Formatted by SpoolHQ). The transcript shows a repair row set apart from the agent's rows. A no-progress stop says so and offers Unblock with a note.
- **Moved to keep `machine.py` under 500 lines**: the gate step went to `quality.run_gates`.
- **Changed behaviour in existing tests**: tests that repeated one identical failure until retries ran out now vary their failures. The notes-file, missing-note and dev-runner `blocked` cases now stop after two attempts for no progress, which is the intended new behaviour.
- **Verified against fakes only** (FakeRunner, fake gates, the real gate runner over `fake_tool.py`), not a replay of a real failing ticket.
