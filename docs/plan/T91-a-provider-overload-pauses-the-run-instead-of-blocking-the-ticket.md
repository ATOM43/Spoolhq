### T91 · A provider overload pauses the run instead of blocking the ticket

An implementer or reviewer run that ends on a provider overload, after the backend's own retries, is paused and resumed by itself, never counted, and after a bounded number of resumes waits for a person instead of blocking. *Depends on: T71 · 5 h*

- The backends' stream parsers report an overload as a distinct outcome from a structured field (an HTTP status or error type in the stream), never matched from free text.
- A backend whose stream has no such field keeps today's behaviour; this file's progress note says which backends have one.
- `agent_stopped` treats the overload as a pause: an `interrupted` attempt with failure class `provider_overloaded`, so it uses no retry and never enters T71's no-progress fingerprint, and a `PAUSED` run with a backing-off resume time.
- Up to `limits.max_overload_resumes` (default 3) overloads in a row resume by themselves; after that the run stays paused for a person and never blocks the ticket. (Scope changed from the first draft, which blocked past `limits.max_usage_pause_h`.)
- The Run tab and `spool run status` show the paused state with its reason and the next retry time, with Resume and Cancel; the unattended summary says how often a ticket paused for an overload.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §1 (4 of 19 blocks were one overload incident) and proposal G.

Interface:

- A new agent outcome, `overloaded`, beside `usage_limited`; a new failure class, `provider_overloaded`; a new setting, `limits.max_overload_resumes`. No new route or command.

Done when:

- [x] A fake backend reporting an overload pauses the run, the attempt is `interrupted`, and the run resumes and finishes without spending a retry <!-- check: gate:test -->
- [x] Resumes back off and stop at `limits.max_overload_resumes`; after that the run is paused for a person and the ticket is not blocked <!-- check: gate:test -->
- [x] An `error` outcome with no overload signal still blocks as before <!-- check: gate:test -->
- [x] An overload message in free text with no structured field is not treated as an overload <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

## Progress

**Signals per backend.** Claude Code (2.1.353) ends the run with a `result` carrying `api_error_type` (the API body's `error.type`) and `api_error_status` (HTTP status); `"overloaded_error"` or `529` is now outcome `overloaded`. The Agent SDK drives the same CLI through the same `ClaudeStreamParser`, so it reports the same. Codex (`codex exec --json`) gives only `{"type":"error","message":"…high demand…"}` and `{"type":"turn.failed","error":{"message":…}}`: prose only, so Codex is unsupported here and still blocks with an `error`. A recorded Codex transcript is the test fixture that pins this. The Claude Code fixture is built from the CLI's documented fields; no live overload was captured.

**Run loop.** `failures.overloaded` finishes the attempt `interrupted` with class `provider_overloaded` and pauses with `reset_at` 5, 15, then 45 minutes on (plus the resume timer's 60 s). The fourth overload in a row (with the default of 3) pauses with no resume time and a reason naming `limits.max_overload_resumes`. Overload attempts are left out of the attempt count in `runs/current` and the unattended summary, which adds `paused N× for a provider overload`. Usage limits are untouched. No schema version was added. A daemon restart turns the paused run `interrupted`, as for any pause; `spool run resume` continues it and the timer is not re-armed.

**History.** The four recorded overload blocks (detailed-local, 2026-12-06, T01 ×2, T02, T03) were all Codex, so none would resume under this change. If Codex reported a structured signal, the first five-minute wait would have covered them: the overloads came at 18:46–18:48 and 18:56, and the next T01 run at 19:19 succeeded.

**Desktop.** Paused states show the run's reason; a timed pause shows the resume time and offers Resume now and Cancel; the failure badge has `Provider overloaded`. Decisions 661–663.
