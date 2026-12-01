### T11 · Quality gates

Deterministic checks that run before any review. *Depends on: T04 · 2 h*

- Run the project's `install`, `lint` and `test` commands in the worktree, each with a timeout.
- A structured result per command: pass or fail, duration, trimmed output that keeps the failing part.
- A "Done when" line can name a command (`` `just test` passes ``); the gate checks it, not the reviewer.
- Gates are code, not an agent: the same input always gives the same result.

Done when:

- [ ] Tests: a failing test, a lint error and a timeout each give the right structured result
- [ ] 50,000 lines of output are trimmed but keep the first failure

## Progress

## T11 · Quality gates

- `services/gates/` (new; imports no other service package, new import-linter contract): `GateStatus`, `GateResult`, `GateRun` (`passed`, `first_failure`, `to_gate_failures()` in T10's `GateFailure` shape) and `DoneWhenCheck` in `model.py`; `split_command` / `check_gate_command` (shell syntax refused), `resolve_program` and `gate_env` in `command.py`; `run_process` in `process.py` (new session, stdin closed, merged output streamed to a 20 MB-capped log, SIGTERM → SIGKILL to the group or `taskkill /T /F` on timeout); the pure output rules in `output.py`; `run_gates` and `check_done_when` in `runner.py`.
- The environment allowlist moved from `services/agents/claude_config.py` to `core/agent_policy.py` (`allowed_env`); `child_env` uses it, unchanged in behaviour.
- `project.yaml`: shell syntax and unclosed quotes in `commands.*` are validation errors; new optional `gates.timeouts` (10–7,200 s; 600/300/900 by default).
- CLI: `spool gates run <project> [--path <dir>]` (new `cli/gates.py`): prints the temporary log folder, one line per gate, each failing gate's excerpt and the failing tests; exits 1 unless all pass.
- Docs: `docs/gates.md`, "Gates" in `docs/architecture.md`, `gates.timeouts` and the shell rule in `docs/project-yaml.md`, the command in the README, the docs index, `docs/testing.md`, DECISIONS 128–138.
- Tests in `tests/services/gates/` (with `fake_tool.py`: `pass`, `fail-test`, `lint-error`, `sleep`, `sleep-with-child`, `flood`, `print-env`, `ansi`, plus `marker` for the never-run check) and `tests/cli/test_gates.py`: failing test, lint error and timeout results; 50,002 lines trimmed with the first failure kept and the full log intact; order and skips; the process tree gone after a timeout (POSIX via the child's pid, Windows via `tasklist`); secrets absent and `CI`/`NO_COLOR` present; shell syntax, quoted arguments and a missing program; ANSI, CRLF and invalid UTF-8; first-failure priority; Vitest names; the cap; "Done when" mapping with an unconfigured command never run; determinism; `gates.timeouts` validation and defaults; the CLI.
- The ticket's flood numbers didn't add up (20,000 + 1 + 29,000 + 1 is 49,002 lines, not 50,002); `fake_tool.py flood` prints a header, 20,000 passing lines, the first failure, 29,998 passing lines, the second failure and `2 failed, 49998 passed`, which is 50,002 lines and matches its own summary.
