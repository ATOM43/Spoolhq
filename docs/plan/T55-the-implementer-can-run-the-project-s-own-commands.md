### T55 · The implementer can run the project's own commands

The implementer can run the project's install, lint and test commands in the worktree. *Depends on: — · 2.5 h*

- Install runs once in a fresh worktree before the first implement.
- The sandboxed agent gets a writable cache directory outside the repo and fail-fast offline settings; the network stays disabled.
- A contract check asserts each backend can run the lint command.

Done when:

- [ ] A fresh worktree is installed before the first implement
- [ ] A failing install blocks the ticket rather than being retried
- [ ] Every installed backend can run the project's lint command and get a real exit code
- [ ] The implementer's network is still disabled (asserted by a test)
- [ ] The implementer prompt names the commands it can run

## Progress

## T55 · The implementer can run the project's own commands

- CI first: main's latest runs (T54) were green; nothing to fix. Plan.md's T55 entry already matched what was built.
- Facts (uv 0.13.1, bwrap with the network unshared): `uv run … ruff check` against a synced `.venv` passes offline; uv writes its cache (lock, interpreter info) on every run, and a read-only cache folder alone fails it (`Could not acquire lock`); without a `.venv`, plain uv fails on the network, `UV_OFFLINE`/`UV_FROZEN` fail in 0.05 s with a clear message. pnpm runs offline with `node_modules` and a read-only home, so nothing was added for it. Installing first was not the whole fix.
- Real backends, a uv project with a lint error: Codex 0.166.0 without the cache folder got exit code 2 (uv couldn't lock `~/.cache/uv`), with it the real exit code 1; Claude Code 2.1.332 got exit code 1 both ways (its sandbox already let uv write its default cache).
- Agents: `AgentPolicy.scratch_dir` and `tool_env()` (`UV_OFFLINE=1`, `UV_FROZEN=1`, `UV_CACHE_DIR`), exported by all three adapters; the folder is the one writable path added (`sandbox.filesystem.allowWrite`; Codex `"<folder>"="write"`, writing roles only); the network stays off.
- Run loop: a per-run `spoolhq-cache-*` temp folder per implement; `preinstall.py` runs `commands.install` before the first implement, outside the sandbox, logged to `<attempt>/preinstall/install.log`, skipped when the stamp in the worktree's git folder names the same command; a failure blocks naming the command, implementer never started.
- Prompt: the implementer is told it can run the lint and test commands, packages are installed and there is no network.
- Tests: contract (`runs_lint` for every adapter, a read-only policy failing the contract, each adapter's uv env and writable folder), the Codex profile's network and writable set, `tool_env`, install once and skipped on retry, a failing install blocking, the prompt line; opt-in `test_real_commands.py` (passed on Claude Code and Codex).
- Docs: `agents.md` (the project's own commands), `run-loop.md`; DECISIONS 483–486.
