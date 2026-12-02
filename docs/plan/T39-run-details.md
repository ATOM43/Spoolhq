### T39 · Run details

See why an attempt passed or failed. *Depends on: T22 · 2 h*

- The right-hand sub-tabs: **Gates** (each command with pass/fail and duration, trimmed output with the first failure highlighted), **Review** (each "Done when" item met or not met with the reviewer's reason, and the verdict) and **Diff** (file list with change counts, unified diff).
- File-edit rows in the transcript expand to a mini diff.
- The drawer's gate and reviewer lines.
- The Gates panel shows the smoke gate (T67) as its own row, "Smoke", and a
  **not_checked** smoke gate with that wording, visibly distinct from passed and
  from skipped.

Done when:

- [ ] A failed gate shows its command, duration and first failure line
- [ ] The review panel shows every "Done when" item with its verdict and reason
- [ ] The diff panel shows each changed file with a unified diff

## Progress

## T39 · Run details

- Inventory: `gates.json` (per `GateResult`: status incl. `error`, `duration_s`, `excerpt` only for a gate that didn't pass, `output_truncated` at the log cap), `review.json` (`ReviewResult`, items with `index`/`item`/`met`/`reason`), `diff.patch` (raw `git diff <base>...HEAD` at each commit) and `{"stopped": …}` for an early stop; all kept as they are (the retry prompt, PR body and policy read them).
- Daemon: `services/runloop/artifacts.py` reshapes them; `…/attempts/{n}/gates` (`name`, `command`, `state`, `duration_ms`, `output`, `first_failure_line`, `truncated`), `…/review` (`verdict`, items `text`/`met`/`reason` in "Done when" order, `summary`), `…/diff` (files with `path`, `old_path`, `status`, counts, `binary`, `patch` cut at 2,000 lines, `truncated`) and `…/transcript` replace the generic `{artifact}` route; a missing file is 404 `not_ready`. Added `GateResult.excerpt_trimmed`, `run_gates(on_gate=…)` with a `gates` `running` step event per gate (`gate`, `command`, `done`), and `review_retries_left` on the ticket detail. TS client regenerated.
- Desktop: `shared/lib` `parsePatch`; `entities/run` `useArtifact` (refetched when its step's event arrives, no polling) and `useRunLimits`; `widgets/run-view` Gates (rows with state icon + label and duration, failed open at its highlighted first failure line, "Output trimmed", "Running just test…" with the rows so far), Review (verdict, summary, each item met/not met with its reason through the safe Markdown), Diff (totals, file list with renames as old → new, unified diff with line numbers, binary and "Diff cut at 2,000 lines" notes), each with loading, error and before/running states; transcript file-edit rows expand to a 50-line mini diff with **Open in Diff**; a finished `?attempt=N` shows its panels. Drawer: "Gates: 2 of 3 passed · test failed" and "Review: changes requested · 4 of 5 met" in Why it needs you and under the latest attempt; the note dialog says "Starts attempt 4 of 6 · 1 review retry left".
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER`, fresh fastapi-react projects, through the API the panels read): `gate-retry` attempt 1 test failed in 1.8 s with first failure `FAILED tests/test_spoolhq_fake.py::test_fake_runner_change - AssertionError…`, review `not_ready`, diff 1 added file +6; attempt 2 all passed, approved 2 of 2, merged. `review-changes` attempt 1 gates passed, changes requested 1 of 2 met ("the fake runner wants one more test"), attempt 2 approved 2 of 2; `review_retries_left` 1. The desktop window itself wasn't opened.
- Tests: daemon (reports for a real fake run per scenario against their schemas, first failure line, timed out/error/skipped, rename/deletion/binary/quoted path diff, a 3,000-line patch cut, CRLF kept, `not_ready` vs `not_found`, gate progress events, retries left), Vitest (parser hunks, numbering, no-newline notes, CRLF; panels' before/running/report states, failed gate open with its line, verdicts and items, file list and selection, binary and truncated notes, inert `<script>`/`javascript:` in output, reasons and diff lines, load error and Retry, mini diff and Open in Diff, finished attempt; drawer lines and the note counter).
- Docs: `api.md` (attempt reports, gate progress, `review_retries_left`), `architecture.md`; DECISIONS 373–376.
