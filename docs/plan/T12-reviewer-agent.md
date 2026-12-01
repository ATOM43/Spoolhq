### T12 · Reviewer agent

A second opinion that never saw how the code was written. *Depends on: T09, T11 · 2.5 h*

- Fresh context: the ticket, the diff and the gate results, never the implementer's transcript.
- Read-only tools.
- Returns schema-checked JSON: each "Done when" item met or not met with a reason, then approve, changes\_requested or needs\_human.
- An invalid response is retried once, then treated as needs\_human.

Done when:

- [ ] Fake-runner tests cover all three verdicts and an invalid response
- [ ] On a seeded diff that skips one "Done when" item, the reviewer names that item

## Progress

## T12 · Reviewer agent

- `services/agents/`: `AgentPolicy.read_only` and `read_only_for(worktree, home)`; for it the adapter passes `--tools Read,Glob,Grep` and `--allowedTools Read Glob Grep` (no Bash rules, Edit or Write) and `init` must list exactly those tools (`ClaudeStreamParser(exact_tools=…)`, `claude_config.requested_tools`). Writing policies are unchanged. `FakeRunner` takes a sequence of transcripts (one per run, raising past the end) and records `calls`.
- `services/review/` (new; may import only `services.agents` and `services.context`, new import-linter contract, and added to the other service contracts): `ReviewInputs` (no transcript, summary or progress field), `ItemVerdict`, `ReviewResult` with `unmet()` in `model.py`; `parse_verdict` / `InvalidVerdict` in `verdict.py` (strict Pydantic schema, index and consistency checks, gate answers merged before consistency); `trim_diff` (150,000 characters) in `diff.py`; `review()` in `reviewer.py` (read-only policy, one retry with the errors, `needs_human` after two invalid answers, outcomes other than `completed` passed through, usage summed). Prompt: `services/context/prompts/reviewer.md.j2`, overridable in `<workspace>/prompts/`.
- CLI: `spool review <project> <ticket> [--path] [--base]` (new `cli/review.py`): clean work tree required, diff `<base>...HEAD`, prints ✓/✗ per item, the verdict and summary; exits 0/1/2.
- Docs: `docs/review.md`, read-only policies and the fake runner's sequences in `docs/agents.md`, "Review" in `docs/architecture.md`, README, docs index, `docs/testing.md`, DECISIONS 139–153.
- Tests in `tests/services/review/`, `tests/cli/test_review.py`, `tests/services/tickets/test_checklist.py` and new cases in `tests/services/agents/`: the three verdicts, invalid then valid, invalid twice, gate override and re-validation, prompt contents, closing-tag injection, outcomes (usage limit, timeout, cancel, error, max turns, budget), diff trimming over 12 files, the parser's error cases, read-only argv and init checks (parser, fake, the adapter through `fake_claude.py`), fresh inputs, the CLI. Fixtures in `tests/fixtures/review/`, including `recorded/real_review.jsonl`.
- Real review (`-m real_agent`, Claude Code 2.1.302, Linux), three runs on the seeded diff: `changes_requested` each time, item 2 (`A test covers parse_slug`) not met, items 1 and 3 present (item 3 not met: no justfile in the scratch repo); one attempt each.
