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

## Progress

## T42 · Repo safety

- Plan: T42 split into T42 · Repo safety (this, 1.5 h, depends on T36) and T43 · Existing repo onboarding (2.5 h, depends on T42); T23 depends on T43; 42 tickets, 97.5 h; critical path unchanged (44 h).
- Inventory (Claude Code 2.1.328, claude-agent-sdk 0.2.176 with Claude Code 2.1.316, Codex CLI 0.166.0): `.claude/settings.json`, `.claude/settings.local.json` and their hooks, `.mcp.json`, `.claude/skills|agents|commands`; Codex `.codex/config.toml`, `.codex/hooks.json`, `.codex/rules`. Instructions only: `CLAUDE.md`, `AGENTS.md`, `.agents/skills`.
- Agents: Claude Code (CLI and SDK) gets `--setting-sources=` next to `--restricted`, `--strict-mcp-config` and `disableAllHooks`; Codex gets `-c projects={"<worktree>"={trust_level="untrusted"}}` (a system config trusting the main repo would trust its worktrees). `services/agents/repo_settings.py`: `unexcluded_settings` on a runner makes the run loop (implementer and reviewer, each attempt) and the planner refuse with "This repo has agent settings SpoolHQ can't override for <backend>: <file>".
- Run loop: after each commit, a `.claude/`, `.codex/` or `.mcp.json` file the branch adds or changes (or git-ignored in the worktree) fails the `policy` step with "The agent changed agent settings: <file>" and blocks the ticket before gates and review.
- Git: every git call already went through `run_git` with an empty `core.hooksPath`; a test now greps `src/` for any other way to start git.
- Tests: per adapter in a fixture repo (allow-all settings and a marker hook in both settings files, a `.mcp.json` server, a project Codex config with the sandbox off): command line loads only SpoolHQ's settings, a denied command is reported and logged, no marker; the simulated refusal (run loop and planner) before the agent starts; planted settings (four paths, and a git-ignored one) block with main unchanged; settings already on main don't; a full run in a repo with `pre-commit`, `post-checkout`, `post-merge`, `post-commit` and `post-rewrite` hooks merges with no marker; worktree add, commit, merge and checkout with an outside `core.hooksPath`; the bypass grep.
- Live: `spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=happy`, a project created from a fixture repo carrying both `.claude` settings files with marker hooks, a `.mcp.json` server, a `.codex/config.toml` with the sandbox off and `notify`, and `core.hooksPath` pointing at six marker git hooks (a plain commit fired three): a hand-added T01 merged as `f0e9055` with tag `ticket/T01`, and no marker file was written. The creation's command check left `backend/tests/__pycache__/` in the repo, so the run first refused the dirty repo until the fixture ignored it (for T43).
- Docs: `agents.md` ("Repo safety"); DECISIONS 385–386.
