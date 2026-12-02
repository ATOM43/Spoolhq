### T71 · Classify failures, stop on no progress, format by code

The three run-loop changes from `claude/run-loop-redesign-notes.md`, which would have saved 27 of the run's 32 rejected attempts. *Depends on: T13, T67 · 3.5 h*

- **Format by code.** The run loop runs the project's declared `format`
  command (an optional template command since T67) after the implementer
  finishes and before the gates, and
  commits its output as part of the attempt, so the reviewer sees formatted
  code. A template without a `format` command keeps today's behaviour.
- **Classify before retrying.** A failure is sorted into one of three classes
  before the loop decides what to do: *mechanical* (handled by the formatter
  step above), *agent-fixable* (the default), and *not fixable by a retry*. The
  not-fixable list starts with exactly one member — the test guard asking for
  `allow_deletions` — and anything unrecognised is agent-fixable, which is
  today's behaviour. A not-fixable failure blocks immediately with the reason
  and the action the human must take.
- **Stop on no progress.** If an attempt ends with the same failure signature
  as the attempt before it, block rather than spending the remaining retries.
  The signature is the gate name plus a normalised failure identity — file and
  rule, not raw text — so a shifted line number does not read as progress.
  Record the signature per attempt so the drawer can show "same failure as
  attempt 2".
- `project.yaml` gains `limits.stop_on_no_progress` (default true) so the old
  behaviour is recoverable for a comparison run.

Done when:

- [ ] Formatting never fails a gate in a project that declares `format`, and
      the formatter's output is in the attempt's commit
- [ ] A test-guard failure asking for `allow_deletions` blocks on its first
      occurrence, naming the files and the ticket-file change needed
- [ ] Replaying the dogfood run's T09 attempts 2 to 4 blocks after attempt 3
- [ ] Replaying T10's attempts 2 and 3 blocks after attempt 3, on an identical
      single-file signature
- [ ] A failure whose line numbers shifted but whose file and rule are the same
      counts as no progress; a different rule in the same file does not
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
