### T10 · Context pack and prompts

What the implementer knows when it starts. *Depends on: T05, T09 · 2 h*

- The prompt combines the ticket, the relevant spec section, `PROGRESS.md`, `DECISIONS.md`, the repo's `CLAUDE.md`, and the last attempt's failures.
- Prompts are Jinja files in the repo, versioned and overridable per project.
- A size budget trims long inputs and notes what was cut.
- The agent ends by writing a short progress entry, which the orchestrator adds to `PROGRESS.md` at merge.

Done when:

- [ ] Snapshot tests of the rendered prompt for a fixture ticket
- [ ] A retry prompt contains the exact failing test names from the previous attempt

## Progress

## T10 · Context pack and prompts

- `services/context/`: frozen inputs (`TicketView`, `DependencyView`, `RepoDocs`, `GateFailure`, `ReviewNote`, `PreviousAttempt` with T07's retry kinds validated, `ContextInputs`) in `model.py`; `build_implementer_prompt(inputs, override_dir=None) -> RenderedPrompt` (`text`, `chars`, `cuts`, `template`) and the generic `render_template` in `render.py`; the default template `prompts/implementer.md.j2` as package data. Imports no other service package (new import-linter contract).
- The prompt: role, rules, commands (stack commands plus read-only git), on a retry a `<previous_attempt>` block (failing tests verbatim, gate output capped at 8,000 characters, review notes, conflicts, user note), the `<ticket>` block, then `<claude_md>`, `<spec>`, `<progress_log>`, `<decisions>`, and the `<progress>` reply contract. Jinja2 sandbox, untrusted text only as variables, closing tags escaped in Python, fences longer than any backtick run, LF only, no paths or dates.
- Budget (`budget.py`): characters, `context.max_chars` (new in `project.yaml`, 20,000–2,000,000, default 120,000); `CLAUDE.md` keeps its beginning (16,000), the spec its outline plus the most relevant sections, `PROGRESS.md` and `DECISIONS.md` their newest `## ` entries (24,000 each); cut notes in each block and in `cuts`; `ContextBudgetError` when the untrimmable parts leave under 2,000 characters.
- Overrides in `<workspace>/prompts/implementer.md.j2`, with one-line errors for undefined variables (with the line), syntax errors and sandbox violations.
- `progress.py`: `extract_progress_note` (last `<progress>` block, collapsed, at most 1,000 characters) and `format_progress_entry` (heading with the merge date, `<`, `>` and `#` lines removed). Nothing writes `PROGRESS.md` yet.
- CLI: `spool prompt show <project> <ticket>` (new `cli/prompt.py`) prints the initial prompt to stdout and `template: default · 2,662 of 120,000 characters` plus any cut notes to stderr.
- Dependency: `jinja2==3.1.6` (BSD-3-Clause). `.gitattributes` forces LF for `daemon/tests/fixtures/**` (the round-trip ticket fixtures keep `-text`).
- Docs: `docs/context.md`, "Context" in `docs/architecture.md`, `context.max_chars` in `docs/project-yaml.md`, the command in the README, DECISIONS 105–117.
- Tests in `tests/services/context/` and `tests/cli/test_prompt.py`: golden-file snapshots of the initial and gate-retry prompts (`tests/fixtures/context/expected/`, rewritten with `SPOOLHQ_UPDATE_SNAPSHOTS=1`), each retry kind, injection (template syntax, closing tags, fences), every budget rule, overrides and their errors, the progress note, `context.max_chars` validation, the CLI, package data in the built wheel, and a guard against `from_string`.
