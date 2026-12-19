### T91 · A provider overload pauses the run instead of blocking the ticket

An implementer or reviewer run that ends on a provider overload, after the backend's own retries, is paused and resumed like a usage limit and never counted. *Depends on: T71 · 3 h*

- The backends' stream parsers report an overload as a distinct outcome from a structured field (an HTTP status or error type in the stream), never matched from free text.
- A backend whose stream has no such field keeps today's behaviour; this file's progress note says which backends have one.
- `agent_stopped` treats the overload as it treats `USAGE_LIMITED`: an `interrupted` attempt and a `PAUSED` run with a resume time and capped backoff, bounded by `limits.max_usage_pause_h`.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §1 (4 of 19 blocks were one overload incident) and proposal G.

Interface:

- A new agent outcome, `overloaded`, beside `usage_limited`; no new route, command or setting.

Done when:

- [ ] A fake backend reporting an overload pauses the run, the attempt is `interrupted`, and the run resumes and finishes without spending a retry <!-- check: gate:test -->
- [ ] An overload lasting past `limits.max_usage_pause_h` blocks the ticket, naming the limit <!-- check: gate:test -->
- [ ] An `error` outcome with no overload signal still blocks as before <!-- check: gate:test -->
- [ ] An overload message in free text with no structured field is not treated as an overload <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->
