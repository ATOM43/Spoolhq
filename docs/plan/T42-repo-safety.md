### T42 · Repo safety

Nothing in a repo can loosen SpoolHQ's limits or run code through SpoolHQ's git calls. *Depends on: T36 · 1.5 h*

- Inventory, from each adapter's current docs, of the files in the working folder it reads that can change permissions, run code or add tools (`.claude/settings.json`, `.claude/settings.local.json`, their hooks, `.mcp.json`, project Codex config), with the version checked; instruction files (`CLAUDE.md`, `AGENTS.md`) grant nothing and stay.
- Every adapter loads only SpoolHQ's per-run settings: the flag or option that limits setting sources, with project MCP servers and hooks off. An adapter that can't exclude such a file is refused before the agent starts: "This repo has agent settings SpoolHQ can't override for <backend>: <file>", with no weaker fallback; checked on the worktree at the start of every attempt.
- Files under `.claude/`, `.codex/` and `.mcp.json` written or changed by the implementer fail the attempt's policy step with "The agent changed agent settings: <file>" and block the ticket; they never reach main.
- Every hook-firing git call SpoolHQ makes (commit, merge, rebase, checkout, worktree add) runs with `-c core.hooksPath=<empty folder SpoolHQ owns>`, through an argument list, in one shared helper; the gates do the checking.
- A "Repo safety" section in `docs/agents.md`; DECISIONS entries.

Done when:

- [ ] A repo containing its own agent settings or hooks can't loosen the per-run limits (tested per adapter)
- [ ] An agent can't plant agent settings that reach main or affect the next attempt
- [ ] SpoolHQ's own git calls never run repo git hooks
