# Testing

`just test` runs every suite: pytest for the daemon, Vitest for the desktop app and `cargo test` for its Rust side. The rules for writing tests are in [CLAUDE.md](../CLAUDE.md#testing).

## Layout

| Package | Tests live in | Notes |
| --- | --- | --- |
| Daemon (`daemon/`) | `daemon/tests/<package>/test_*.py`, mirroring `src/spoolhq/` | See [Daemon test layout](#daemon-test-layout). |
| Desktop UI (`desktop/src/`) | next to the code, `*.test.ts` / `*.test.tsx` | jsdom, setup in `src/shared/lib/test-setup.ts`; Tauri calls are mocked. |
| Desktop Rust (`desktop/src-tauri/`) | `#[cfg(test)] mod tests` in the same file | Uses a temp `SPOOLHQ_HOME`. |

### Daemon test layout

```text
daemon/tests/
  conftest.py      # autouse home/projects_dir, fixtures used by more than one folder, FIXTURES_DIR
  test_layout.py   # guards this layout
  fixtures/        # shared data: ticket files, the dashboard plan, agent transcripts,
                   # context/ (prompt inputs and golden prompts in expected/),
                   # review/ (the T07 ticket, its seeded diff, reviewer transcripts),
                   # planner/ (the dashboard spec, its recorded plan run, the golden prompt)
  skips.py         # pytest --expected-skips, checked against expected_skips.toml
  core/  api/  cli/
  templates/       # generate, lint, format and smoke the real fastapi-react template
  services/
    projects/  tickets/  scheduler/  runs/
    git/           # conftest.py: wt_repo, wt_root, manager
    agents/        # conftest.py: worktree, user_home, policy; fake_claude.py
    context/       # conftest.py: fixture_inputs, assert_snapshot (SPOOLHQ_UPDATE_SNAPSHOTS=1)
    gates/         # fake_tool.py (run it with fake_tool_cmd from tests/conftest.py)
    review/        # conftest.py: worktree, inputs (the T07 fixture ticket and seeded diff)
    planner/       # uses plan_project, dashboard_plan() and plan_transcript() from tests/conftest.py
    templates/     # uses make_template(), make_git_template(), fixture_contract() and git_identity
                   # from tests/conftest.py
    runloop/       # conftest.py: transcripts (generated), FakeGates, ManualClock, Merging, make_loop;
                   # crash_child.py (an integration that dies at a journal state)
```

- **New tests go in the folder that mirrors the code they test:** `src/spoolhq/services/runs/bus.py` → `tests/services/runs/test_bus.py`, `src/spoolhq/cli/plan.py` → `tests/cli/test_plan.py`. Don't repeat the folder in the file name (`tests/cli/test_plan.py`, not `test_cli_plan.py`). Only `test_layout.py` sits directly in `tests/`.
- **Every test folder has an empty `__init__.py`**, `tests/` included, so files with the same name in different folders (`runs/test_recovery.py`, `git/test_recovery.py`) don't collide. Import shared helpers as `from tests.conftest import run_git`.
- **Fixtures live in the `conftest.py` of the only folder that uses them**; a fixture or helper used by more than one folder stays in `tests/conftest.py`. When unsure, keep it at the top.
- **Shared data stays in `tests/fixtures/`**; find it through `FIXTURES_DIR` from `tests/conftest.py`, never relative to a test file.
- **Integration tests are marked, not foldered:** `@pytest.mark.integration` wherever the test belongs.
- `tests/test_layout.py` fails on a test file directly in `tests/`, a test folder with no matching package under `src/spoolhq/`, or a test folder without `__init__.py`.

### Daemon fixtures

- `home` (autouse): points `SPOOLHQ_HOME` at a fresh tmp dir and clears every other `SPOOLHQ_*` variable, for every test. No test touches `~/.spoolhq`.
- `no_claude_variables` (autouse): clears the `CLAUDE*` and `ANTHROPIC_*` variables, so the tests give the same result inside a Claude Code session; tests marked `real_agent` keep them for the CLI's login.
- `projects_dir` (autouse): points `SPOOLHQ_PROJECTS_DIR` at a tmp dir (not created), so no test touches `~/spoolhq-projects`.
- `git_repo`: a fresh repository with one commit on `main`, independent of the user's git config.
- `client`: a FastAPI `TestClient` for the app, with a fixed test token (`token`).
- `free_port`: an unused port on 127.0.0.1.
- `plan_project`: `demo` with the dashboard spec as its `CONTEXT.md`; `dashboard_plan()` returns the recorded 18-ticket plan and `plan_transcript(path, plan)` writes a planner run ending with any plan.
- `symlinks`: skips the test where the user may not make symlinks. GitHub's Windows runners can, so such a test isn't an expected skip.
- `git_identity`: sets `GIT_AUTHOR_*` and `GIT_COMMITTER_*`, so commits work on a runner with no git config. `make_template(folder, contract=…, copier_yml=…, files=…)` writes a small Copier template whose commands run a passing `fake_tool.py` (`fixture_contract(test=None)` leaves one out); `make_git_template(tmp_path)` commits one into a local bare repo and returns its path and commit.
- `run_project` / `run_client`: `demo` with the ready T07 fixture ticket and passing `fake_tool.py` gates, and an app whose run loop uses fake agents (for `tests/api/` and `tests/cli/`).

### Unit and integration tests

Unit tests never use the network, a real model or the real home folder. Tests that start a subprocess or are slow are marked `@pytest.mark.integration` (or `pytestmark = pytest.mark.integration` for a whole file, as in `tests/cli/test_serve.py`). `just test` and CI run both.

### Tests that pass on Linux and fail elsewhere

- **Line endings:** `write_text` writes `\r\n` on Windows, and git there may have `core.autocrlf` on. Where bytes or a git diff count, pass `newline="\n"` (`commit_file` does) and use `isolated_git`.
- **Git identity:** runners have none. A test that commits uses `git_identity`; try it with `GIT_CONFIG_GLOBAL` set to an empty file.
- **Local HTTP servers:** `http.server.HTTPServer` looks up its own host name, 35 s on a macOS runner. Override `server_bind` as `tests/services/gates/fake_app.py` does.
- **What stays in the temporary folder:** pytest keeps the `tmp_path` of failed tests, of one run (`daemon/pyproject.toml`). Everything else that a test or a program it starts writes to the system's temporary folder lands in a folder of the session and goes with it (`temporary_files` in `tests/conftest.py`). A folder that a whole module shares comes from `tempfile.mkdtemp()`, since pytest keeps those of `tmp_path_factory.mktemp()`.
- **Test ids:** pytest puts the id in an environment variable, at most 32,767 characters on Windows. Give a parameter with long data its own `ids`. `tests/test_layout.py` checks it.
- **A worktree's `.git` file:** git for Windows hides it, and Windows refuses to open a hidden file for writing (`PermissionError`). Replace it with `write_git_file` from `tests/conftest.py`.
- **Processes:** starting one is slow on Windows; most of the suite's time there is git.
- **The shorter set:** Windows and macOS run `tests/services/runloop/test_every_call.py` with one error (`os`) and one request (`cancel`), Linux with all of them. The parameters choose this, so nothing is skipped.

### Expected skips

In CI a skipped test fails the job unless `daemon/tests/expected_skips.toml` lists it, with its reason and the platforms it skips on. A listed test that neither skipped nor ran (renamed, deleted, deselected) fails too. The check is `pytest --expected-skips SECTION` (`tests/skips.py`), with one section per job:

- `daemon`: the daemon job. Its entries are the tests that need a real agent or GitHub repository, the ones the Template smoke workflow runs instead, and the platform-specific ones.
- `template`: the Template smoke workflow, which runs all of `tests/templates/`. It is empty: that job installs every tool, so nothing may skip.

When the check fails, make the test run. Add an entry only if the test can't run in that job. `just test` doesn't apply the check, since a developer's machine may lack a tool; `just test-daemon --expected-skips=daemon` does.

## Running tests

| To run… | Command |
| --- | --- |
| Everything, with coverage | `just test` |
| Daemon only | `uv run --directory daemon pytest` |
| Daemon unit tests only | `uv run --directory daemon pytest -m "not integration"` |
| Daemon integration tests only | `uv run --directory daemon pytest -m integration` |
| One daemon file or test | `uv run --directory daemon pytest tests/core/test_auth.py::test_token_is_created_once_and_reused` |
| Desktop UI only | `pnpm --dir desktop exec vitest run` |
| One desktop file | `pnpm --dir desktop exec vitest run src/entities/daemon/model/status.test.ts` |
| Desktop UI in watch mode | `pnpm --dir desktop exec vitest` |
| Desktop Rust only | `cargo test --manifest-path desktop/src-tauri/Cargo.toml --locked` |

Paths after `uv run --directory daemon` and `pnpm --dir desktop` are relative to that package.

## Coverage

- **Daemon: 85% line coverage, enforced.** `just test` runs pytest with `--cov=spoolhq --cov-report=term-missing --cov-fail-under=85`, so it (and CI) fails below the floor. The report lists the missing lines per file. Coverage uses Python's `sys.monitoring` (`core = "sysmon"`), which finds the same lines without slowing the tests. Only `if TYPE_CHECKING:` blocks are excluded (`[tool.coverage.report]` in `daemon/pyproject.toml`); `# pragma: no cover` has no effect. The floor will be raised as the code grows.
- **Desktop UI: reported, no threshold yet.** `just test` runs `vitest run --coverage` (v8 provider, settings in `desktop/vitest.config.ts`) and prints a table for `src/`.

Running a single test or file with the commands above skips coverage, so the floor never fails a partial run. Add `--cov=spoolhq --cov-report=term-missing` (pytest) or `--coverage` (Vitest) to see it.

## Fake agent runner

Tests never run a real agent. `FakeRunner(transcript)` (`services/agents/fake.py`) replays a recorded Claude Code `stream-json` file behind the `AgentRunner` interface, through the same parser and callbacks as a real run, and performs the transcript's `Write` calls inside the worktree. Transcripts live in `tests/fixtures/agents/claude/` (find them through `AGENT_FIXTURES` from `tests/conftest.py`).

To test the Claude Code adapter itself, pass `fake_claude_cmd(scenario, record, *options)` as `ClaudeCliRunner(claude_cmd=…)`, with `platform="linux"` and `which=sandbox_which`: it runs `tests/services/agents/fake_claude.py`, a stand-in `claude` binary that answers `--version` and `auth status`, records its argv, environment and stdin, and prints the scenario. These tests start a subprocess, so they are marked `integration`.

`FakeRunner([a, b])` replays `a` on the first run and `b` on the second (and raises on a third), so retries can be tested; `fake.calls` holds each run's prompt and policy. The reviewer's ticket, seeded diff and transcripts are in `tests/fixtures/review/` (`REVIEW_FIXTURES`).

Four tests use the real `claude` CLI and a real model, all marked `real_agent`: `tests/services/agents/test_real_run.py` (one implementer run), `tests/services/review/test_real_run.py` (a review of the seeded diff), `tests/services/runloop/test_real_run.py` (a whole run of a tiny ticket, both roles) and `tests/services/planner/test_real_run.py` (a plan for a small CLI tool). They are skipped unless `SPOOLHQ_REAL_AGENT=1` and `claude auth status` is logged in; `SPOOLHQ_RECORD=1` also saves their anonymised streams to `tests/fixtures/agents/claude/recorded/real_run.jsonl` and `tests/fixtures/review/recorded/real_review.jsonl`. See [agents.md](agents.md#the-fake-runner).

## Watching a run without a model

`just dev-fake scenario=happy` runs `just dev` with `SPOOLHQ_DEV_FAKE_RUNNER=happy`. The daemon reads the variable once at start, logs `Fake runner active: happy`, and gives every role (planner, implementer, reviewer) a `FakeRunner` whatever `project.yaml` says. Messages are replayed about 0.5 s apart, so the Run tab plays the run live. `GET /api/agents` reports `fake_runner`, Settings → Agents shows "Fake runner (dev): <scenario>" and Home's top bar an amber **Fake runner** chip.

| Scenario | What happens |
| --- | --- |
| `happy` | Implements, the gates pass, the reviewer approves, the ticket merges. |
| `gate-retry` | The first attempt fails the test gate, the second passes, then it merges. |
| `review-changes` | The reviewer requests changes once, then approves. |
| `blocked` | The test gate fails on every attempt and the ticket blocks. |
| `plan` | The design run finds no UI and the planner returns a valid 3-ticket draft plan (every scenario but `ui-spec` plans this way). A project with reference images can't plan with the fake runner. |
| `ticket-draft` | Like `happy`; asked to draft tickets, the planner returns one draft built from the request, or two (D2 depending on D1) when the request contains the word "split" (every scenario drafts this way). |
| `ui-spec` | Like `happy`, but the design run writes a UI spec with two new screens, and the planner's messages are 1.5 s apart: time to watch the planning panel, cancel it, or plan beside a running ticket. |
| `stack` | Like `happy`, with the planner's messages 1.5 s apart. Plan an empty project without commands to watch the choice of its stack; every scenario but `new-stack` chooses the first built-in template there. |
| `long-description` | Like `happy`, but a description of an existing project has 40 long features, so each is shortened, and its messages are 1.5 s apart. Every scenario describes a project with code in a folder; with code only in the root the answer can't be read, which shows the failure. |
| `new-stack` | In an empty project without commands, answers that no template fits and names a small Python stack; the first ticket writes its justfile, manifest and test, which `uv` then locks and installs for real. |

The transcripts are in `daemon/src/spoolhq/devtools/scenarios/`. Implementers write `backend/tests/test_spoolhq_fake.py` (the built-in `fastapi-react` layout) through the fake runner's worktree check, so the project's real gates run on a real change; on another stack the test gate won't fail as `gate-retry` and `blocked` expect. The reviewer's answer gets one result per "Done when" item from its prompt. Each role's transcripts cycle across tickets for as long as the daemon runs.

The daemon refuses to start, with `SPOOLHQ_DEV_FAKE_RUNNER is for development only`, in a packaged build (`sys.frozen`) or for an unknown scenario. The packaged build leaves `spoolhq.devtools` out and its build fails if it gets in ([packaging.md](packaging.md)).

## A plan in the repository

Tests build such a project with `tests/repo_plan.py`, which commits `.spoolhq/` with exact bytes and commits links without making one on disk, so they also run on Windows. Nothing of it runs before `confirm_now(projects_dir)` [confirms its commands](project-yaml.md#confirming-the-commands). `tests/api/test_nothing_runs_unseen.py` lists every API route and CLI command as one that starts something or one that doesn't: a new one fails it until it is sorted in.

A project with `plan: repository` needs a file of the plan in a commit before it loads; an empty `project.yaml` is enough. `tests/services/moving/conftest.py` has a project with one of everything that [a move](project-yaml.md#moving-the-plan) must keep, and `test_stops.py` there stops the move after each step.
