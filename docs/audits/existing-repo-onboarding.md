# Audit · What happens when an existing repo is opened in SpoolHQ

Date: 2026-12-18. SpoolHQ at `11586b2`. Read-only on product code. Every repository was a copy under `/tmp`; nothing was committed or pushed in any of them.

## How it was run

- An isolated daemon (`spool serve`) on port 18765 with its own `SPOOLHQ_HOME`, `SPOOLHQ_PROJECTS_DIR` and `SPOOLHQ_WORKTREES_DIR` in a scratch folder, and `SPOOLHQ_DEV_FAKE_RUNNER=happy`. Calls went through the REST API (`POST /api/repos/inspect`, `POST /api/projects`, `GET /api/jobs/{id}`), which is what the New project dialog calls, and through the CLI (`spool init`, `spool gates run`, `spool prompt show`, `spool plan generate`).
- Copies:
  - **audit-1**: `sim-results-dashboard`, FastAPI + React. It has a Makefile, a tracked `DECISIONS.md` and a git-ignored `CLAUDE.md` and `.claude/`. GitHub `origin`.
  - **audit-2**: `local-llm`, shell scripts and config, no unit tests, branch `master`, no remote. The git-ignored `models/`, `llamacpp*/` and `webui/` (about 57 GB) were left out of the copy.
  - **audit-3**: `vanorq`, Kotlin Multiplatform with Gradle, on the feature branch `active-dev/circle-vnext-qr-flow`, with a GitHub `origin` and `.codex/` settings. This is the third shape: not Python or TypeScript. `build/` and `.gradle/` were left out.
  - Small scratch repos under `/tmp/audit-git` for the git-state cases: detached HEAD, a submodule, no commits, a GitLab origin, and a committed symlink.
- Each copy with a GitHub origin had `remote.origin.pushurl` pointed at a local bare repo under `/tmp/audit-sink`. That turned out not to protect anything, because SpoolHQ pushes to a literal URL (finding G1). No push happened, since no project was given a `git.remote`.
- **Not run:** the full ticket run (`spool run next audit-one`) was blocked by the session's permission classifier. Merge-time behaviour was shown by calling the merge's own notes functions, in the order `services/runloop/integration.py:373-381` calls them, on throwaway clones. See "Could not test".

## 1 · Built or not built

| Ticket | Verdict | Evidence |
| --- | --- | --- |
| T42 Repo safety | **Built** | `services/agents/repo_settings.py` (`settings_files`, `unexcluded_settings`). The policy step refuses agent-written `.claude/`, `.codex/` and `.mcp.json`. `services/git/runner.py` `hook_and_signing_options` passes `-c core.hooksPath=<home>/hooks-disabled` on every git call. Observed: inspect listed `.claude/settings.json` (audit-1) and `.codex/hooks.json` with the `.codex/skills/**` files (audit-3). |
| T43 Existing repo onboarding | **Built**, with gaps below | `services/creation/inspect.py`, `api/routers/repos.py` (`POST /api/repos/inspect`; the body field is `path`), `services/creation/job.py` (`checks_worktree`, `BASELINE_MESSAGE`), `desktop/src/features/project-create/model/form.ts:79-90` (pre-fill). The ticket-id lock is in its follow-up. Its rule "DECISIONS.md is created only when missing" is undercut by T46's conversion of an existing one (F1). |
| T46 Notes layout in templates and old projects | **Built** | `services/notes/convert.py`, `services/gates/size.py`, `templates/fastapi-react/`. |
| T64 The same notes layout in managed projects | **Built** | `services/notes/write.py` (`docs/progress/T<NN>.md` and the five recent entries), `services/notes/check.py`. |
| T74 Reserved names | **Not built** | No `INDEX.md` or reserved-name code in `services/` (grep). Plan row only. |

## 2 · The path a user takes, and what each repo did

**Path.** In the app, New project → "Existing repo" → pick a folder. The dialog calls `POST /api/repos/inspect`, which reads files and asks git but runs nothing. It pre-fills the detected `install`, `lint` and `test` ("Detected from <file>") and puts a GitHub `origin` into More → remote ("Detected from origin"). A dirty repo keeps Create disabled. Create calls `POST /api/projects`, which starts a 4-step job:

1. Create workspace: writes `<projects>/<name>/project.yaml`, `CONTEXT.md`, `tickets/` and `runs/`.
2. Prepare repo: `ensure_clean` again.
3. Check commands: runs install, lint and test in a detached worktree of `HEAD` at `<worktrees>/<name>/T00`, removed afterwards.
4. Initial commit: skipped for an existing repo.

**Nothing is written into the repo at creation.** The CLI `spool init --source existing` does the same, without detection.

**Refused:** a dirty tree, including untracked files; a detached HEAD; no commits; not a git repo; the home folder, the disk root, SpoolHQ's own folders, or a symlinked path; an empty install, lint or test command; shell syntax in a command.

**audit-1, sim-results-dashboard.** Inspect:

```
"branch": "main", "clean": false, "dirty": ["?? Inputs/p100/"],
"origin": "git@github.com:ATOM43/sim-results-dashboard.git",
"commands": {"install": "make install", "lint": "make lint", "test": "make test", "source": "Makefile"},
"agent_settings": [".claude/settings.json"], "notes_missing": ["PROGRESS.md"]
```

Create, as-is: `repo /tmp/audit-1 has uncommitted changes; commit or stash them first: ?? Inputs/p100/`, from both the API and `spool init`. After `Inputs/p100/` went into the copy's `.git/info/exclude`, the job succeeded: workspace, repo and commands (install, lint and test, 20.7 s) passed, and commit was skipped. The repo was unchanged: `git status --porcelain` was empty and the worktree list showed only main. The resulting `project.yaml` has only `install/lint/test`, `git: {}`, `coverage_floor: 0.0` and no `coverage_report`. `agents.backends` is `{}`, which matters at planning (F7).

**audit-2, local-llm.** Inspect reported 7 dirty files, `origin: null`, every command `null` and both notes files missing. After `git stash -u` in the copy, `"commands": {}` gave `Set the install command` (field `commands.install`). The only test, `scripts/test.sh`, needs a running llama server and a GPU, so the realistic entry is a placeholder. With `install`, `lint` and `test` all set to `true` the job **succeeded in 0.018 s with no warning**.

**audit-3, vanorq.** Inspect reported the feature branch, 113 dirty files, the GitHub origin, no commands and 11 agent-settings files. After `git stash -u`:

- `./gradlew --version` → `The install command couldn't start` / `gate 'install': program './gradlew' not found on PATH`. The file is there. It is committed as mode `100644` (`git ls-files -s gradlew`), so the `HEAD` worktree's copy isn't executable. The message names the wrong cause (F4).
- `bash ./gradlew --version / help / test` → `Your tests fail before any change: bash ./gradlew test`, with `SDK location not found ... '<worktrees>/audit-3/T00/local.properties'`. `local.properties` is git-ignored (`.gitignore:20`), so it isn't in the worktree, and `JAVA_HOME` is not in the gate env allowlist (`core/agent_policy.py`). The repo's tests aren't what failed; the checkout is. Creation has no way past this except a fake test command.
- With `test` set to `bash ./gradlew help` it succeeded, and `project.yaml` got **`default_branch: active-dev/circle-vnext-qr-flow`**, silently (G2).

## 3 · The command contract

Detection: `services/creation/inspect.py:135-144`. It takes the first of justfile, Makefile, `package.json` and `pyproject.toml` (with `uv.lock`), and only for `install`, `lint` and `test`. `format`, `format_check`, `smoke` and `start` are never detected, never asked for, and only copied from a template's contract (`job.py:49, 262-264`).

| Repo | install | lint | test | format | format_check | smoke | start |
| --- | --- | --- | --- | --- | --- | --- | --- |
| audit-1 | `make install` (detected) | `make lint` (detected) | `make test` (detected) | empty; the Makefile has a `format` target, not detected | empty | empty | empty; the Makefile has `dev`/`dev-api` |
| audit-2 | none detected; user typed `true`, accepted | `true` | `true` | empty | empty | empty | empty |
| audit-3 | none detected (Gradle not known); `./gradlew` refused as "not found" | user typed | baseline failed for an environment reason | empty | empty | empty | empty |

What each gate does when its command is missing. Observed with `spool gates run audit-one`; code cited otherwise.

```
✓ install  make install  1.0 s
- format  skipped: project.yaml declares neither commands.format_check nor commands.format
✓ lint  make lint  4.7 s
✓ test  make test  7.9 s
- smoke  not checked (no command declared)
spool gates exit=0
```

| Gate | Missing command | Status | Correct? |
| --- | --- | --- | --- |
| install / lint / test | Creation refuses an empty one. If removed from `project.yaml` later: `runner.py:104` | `skipped` | A test gate that quietly skips should be `not_checked`, not `skipped`. |
| format | `runner.py:95-96` | `skipped` | **No.** Formatting was not verified, which is exactly what `not_checked` is for. The automatic format repair never fires either, because it needs `commands.format`. |
| smoke | `runner.py:101-102` | `not_checked` | Yes. |
| acceptance | The authoring pass refuses `http` cases without `start` (`planner/acceptance.py:174`); no cases gives `not_checked`. A hand-written `http` case with no `start` **fails** (`gates/acceptance.py:220`, every case "not run"). | `not_checked` / `failed` | Yes. |
| coverage | No `coverage_report`: a note, "Coverage not compared: no gates.coverage_report in project.yaml" (`runloop/quality.py:47-49`); `coverage_floor` is 0 | not a gate row | Confirmed: nothing bounds coverage erosion in an existing repo. |
| test guard | Runs, but default `gates.test_paths` matched **0 of 119** test files in audit-3 (`src/test/**/*Test.kt`, `androidTest`, Swift) | effectively off | **No.** A ticket could delete every Kotlin test. |
| file size | Built in, always runs | — | Yes. |

`skipped` versus `not_checked`: `GATE_OK` (`gates/model.py:44`) counts both as non-failing. The text output keeps them apart, but `spool gates run` **exits 0** with smoke `not_checked` and format skipped, even though its help says "exit 1 unless all pass".

## 4 · File clashes, demonstrated

`CLAUDE.md` is never written by SpoolHQ in any path; it is only read. The other notes files are written at merge by `convert_notes` then `write_notes`. Results on throwaway clones:

**F1a. audit-1's real `DECISIONS.md`** (a prose design doc: headings, tables, 38 bullets) makes every merge fail:

```
BLOCKED: DECISIONS.md couldn't be converted: line 21 isn't part of an entry: ## Data model
```

At `integration.py:312-315` that problem abandons the integration as FAILED, after the agent's work, the gates and the review have all passed. **No ticket in this repo can ever merge.**

**F1b. A deliberate clash** in a clone of audit-2: a hand-kept `PROGRESS.md` changelog, a bulleted `DECISIONS.md`, `docs/decisions/0001-use-llama-swap.md` (an ADR), a team-owned `docs/decisions/general.md`, and a `CLAUDE.md`.

```
converted: ['DECISIONS.md', 'docs/decisions/general.md']
changes: ['PROGRESS.md: added the spoolhq:recent markers at the end',
          'DECISIONS.md: moved 2 entries word for word to docs/decisions/general.md; DECISIONS.md is now the index']
written: ['docs/progress/T01.md', 'PROGRESS.md', 'docs/decisions/testing.md', 'DECISIONS.md']
notes_problems: []
```

Before and after:

```diff
--- DECISIONS.md (before)
+++ DECISIONS.md (after)
 See docs/decisions/ for ADRs.
-- Models live outside git.
-- One llama-swap config, generated.
+001 · Models live outside git. · docs/decisions/general.md
+002 · One llama-swap config, generated. · docs/decisions/general.md
+003 · Fake test lives in backend/tests · docs/decisions/testing.md
--- docs/decisions/general.md (team-owned, before)
+++ docs/decisions/general.md (after)
 Our own notes; not numbered.
+
+001. Models live outside git.
+
+002. One llama-swap config, generated.
--- PROGRESS.md: kept byte for byte, with markers and a T01 entry appended at the end
```

`CLAUDE.md` and `0001-use-llama-swap.md` were unchanged.

**F1c. An existing `docs/progress/T01.md` is overwritten.** Before: `Team's own week-1 progress report. KEEP`. After: `# T01 · Add a smoke test (2026-12-18)` and the note. `write_note_file` writes unconditionally (`notes/write.py:75`), and the file is staged into the merge commit.

| File already in the repo | What happens |
| --- | --- |
| `CLAUDE.md` | Left alone, never written. It is read into every implementer prompt (S2). |
| `PROGRESS.md` | Appended: kept, with markers added at the end. |
| `DECISIONS.md` with `N.`/`-` entries only | Rewritten: entries moved to `docs/decisions/general.md`, the file turned into an index. |
| `DECISIONS.md` with any other structure (headings between bullets, tables) | Every merge refused. |
| `docs/decisions/general.md` (own) | Appended to. |
| `docs/decisions/<area>.md` for an area SpoolHQ writes | Appended to (same code). |
| `docs/decisions/` with other files | Left alone. |
| `docs/progress/T<NN>.md` | Overwritten. |

## 5 · Git state

**Could commit or push somewhere the user didn't intend. These come first.**

- **G1. The origin pre-fill means a push of every merged ticket to the user's real GitHub.** `form.ts:90` copies a GitHub `origin` into the remote field whenever it is empty. With a remote and the default preset `direct_unless_risky`, every ticket under the diff and protected-path limits is pushed straight to `refs/heads/<default_branch>` (`runloop/delivery.py:140-153`, `git/remote.py:78-86`). The push goes to the literal URL (`push --porcelain -- <url> <sha>:<ref>`), never to the remote by name. So the user's own `remote.origin.pushurl` or `pushInsteadOf` guard is **bypassed**: the one set on audit-1 and audit-3 for this audit wouldn't have stopped it. Not exercised live (see "Could not test"); traced in code.
- **G2. The push target is whatever branch was checked out at creation.** `current_branch` accepts any branch (`creation/request.py:331-338`) and becomes `default_branch`, with no notice beyond the "on <branch>" line. Observed: audit-3 got `default_branch: active-dev/circle-vnext-qr-flow`. With G1, merged tickets would be pushed to that feature branch on GitHub, and local merges land on it too.
- **G3. `spool gates run <project>` writes to the user's real checkout.** It defaults to the project's repository, not a worktree. `make install` (`npm install`) rewrote `frontend/package-lock.json` (`1 file changed, 51 insertions(+), 62 deletions(-)`) in audit-1. No commit, but the next run then refuses the repo as dirty. The file was reset in the copy afterwards.

**The other cases:**

| Case | Detected? | What happens (observed unless cited) |
| --- | --- | --- |
| Uncommitted changes, including untracked | **Detected** | Inspect lists them and Create is disabled. API and CLI refuse with the file list. Checked again in step 2. |
| Branch other than main | **Silent** | Becomes `default_branch` (G2). `master` (audit-2) works. |
| Remote SpoolHQ didn't configure | **Partly** | A GitHub origin is detected and pre-filled (G1). A non-GitHub origin (`https://gitlab.com/x/y.git`) gives `origin: null`: dropped silently, and nothing is ever pushed to it. No call uses a remote by name (`git/remote.py`, grep of `services/`). |
| Submodules | **Silent** at inspect | The `T00` worktree has an empty submodule folder (`git worktree add` with no `submodule update`; ticket worktrees likewise, `git/worktrees.py:293`). `test -f child/f` → `Your tests fail before any change: test -f child/f`. Wrong cause. |
| LFS | **Not detected** (code) | Not testable: `git-lfs` isn't installed here. Nothing in inspect or creation looks at `.gitattributes` `filter=lfs`. |
| Detached HEAD | **Detected** | `Check out a branch first; HEAD is detached`. |
| No commits | **Detected** | `The repository has no commits yet`. |

## 6 · Security

**S1. Repo commands do run, with no confinement beyond the environment.**

- **When:**
  - At creation, step "Check commands" (`creation/job.py:315-342`). `make install` runs the Makefile, which runs `npm install` (package lifecycle scripts) and `uv sync` (build backends).
  - At every ticket's gates (`gates/runner.py:61`).
  - On the app's Test button (`try_command`).
  - On `spool gates run`, in the real checkout (G3).
- **Confinement:**
  - No shell: `split_command` refuses `&& || | ; > < \` $(`, at `gates/command.py:13-47`.
  - The environment is an allowlist plus a secret-name strip (`gate_env`, `command.py:65-73`).
  - There is a timeout and the process tree is killed (`gates/process.py`).
  - **There is no sandbox, no network restriction and no filesystem restriction.** The command runs as the user. `make`, `just` and `npm` hand control to repo files, so the repo decides what runs. The agent's command allowlist limits the agent, not the gates.
- **The checks worktree is "your last commit"**, so dirty files are excluded. Committed repo code runs before the user has approved anything except the command name.

**S2. Repo content reaching gate commands, prompts or `-c` arguments.**

- **Gate commands: no.** Detection turns repo files into fixed strings only: `f"{tool} {gate}"` (`inspect.py:73`), `{pm} install/run lint/test` (`:90-94`), `uv sync / uv run ruff check . / uv run pytest` (`:127-131`). Commands otherwise come only from `project.yaml`. Acceptance case commands go through `exact_command`/`command_refusal` (`command.py:76-106`).
- **`git -c`: no.** Only fixed options (`GLOBAL_OPTIONS`, `hook_and_signing_options`). Repo values are separate arguments after them (`git/runner.py`). Diffs that read content pass `--no-ext-diff --no-textconv` (`runloop/guards.py:116-121`, `git/diffstat.py:57`); the others are `--name-only`/`--raw`.
- **Prompts: yes, and with two defects.** `read_repo_docs` (`context/decisions.py:23-32, 94`) puts `CLAUDE.md`, `PROGRESS.md` and `DECISIONS.md`, and the area files an index names, into the implementer prompt. They are fenced, closing tags are escaped, and the prompt marks them as data. But:
  - **S2a. Symlinks are followed.** `_read` uses `is_file()` and `read_text()`, no symlink check and no size cap. A repo that commits `CLAUDE.md -> /tmp/audit-git/outside/secret.txt` put the outside file into the prompt, and so on to the model provider:

    ```
    $ spool prompt show audit-link T01
    41 <claude_md>
    42 ```
    43 OUTSIDE-MARKER-7f3a not part of the repo
    ```

    An absolute or `../` symlink can point at any file the user can read. `inspect.py:50-54` does check for symlinks and caps at 1 MB; this reader doesn't.
  - **S2b. They are read from the user's checkout, not the ticket's worktree.** `prompting.py:183` sets `repo = ctx.project.repo_path`. audit-1's `CLAUDE.md` is git-ignored, yet it is in the prompt (`<claude_md>` with its graphify rules). That means local, never-committed files, and their "run `graphify update .`" instructions contradict the prompt's command list.
- **Planner.** Its prompt gets no repo docs. It runs as a read-only agent with `cwd` = the user's checkout (`planner/planner.py:91`), so it can read ignored files such as `.env`, subject to the agent policy.

**S3. Git hooks are disabled for SpoolHQ's own git calls.** Every call goes through `run_git` with `-c core.hooksPath=<home>/hooks-disabled` (refused if that folder isn't empty), `core.fsmonitor=false` and signing off. A test greps `src/` for other ways to start git (T42 note). The fake-runner T42 run had marker hooks with none firing. **Still honoured from the repo's `.git/config`:** `core.sshCommand` on fetch and push (`remote_env` keeps it by design), `url.*.insteadOf`, and filter drivers a global config defines (git-lfs). That config is the user's own, not committed content. A gate command that itself calls git (a Makefile recipe running `git commit`, `pre-commit`) runs with the repo's hooks: gates don't get the hooks override. Not exercised.

## 7 · Planning against existing code

Spec (audit-1, 15 lines): "Add a CSV export of one result's samples and a Download CSV link".

- **First attempt failed at once:**

  ```
  error: planner run ended: error: No model is set for claude-code-cli: set agents.backends.claude-code-cli.model ...
  ```

  Creation never asks for a model, so the first plan of an existing-repo project fails until `project.yaml` is edited by hand (F7). After setting `claude-sonnet-5-5` in the scratch workspace: `wrote 2 draft tickets (5h)` in 12.5 s, `problems: none`. Plus a note that the hand-made T01 uses the old Done-when format.
- **What reached the planner:**
  - The spec.
  - The existing tickets.
  - The gate list.
  - **No code map.** `spool plan generate` passes none (`cli/plan.py`), unlike the daemon path at `runloop/planning.py:139`.
  - The test-evidence inventory, **cut from 33,125 to 7,736 characters**, by order and not by relevance: `kept the first 5 of 21 evidence sources; left out: backend/tests/api/test_results.py, ...`. The one test file about results, the subject of the spec, was dropped (`planner/evidence.py:197-211`).
  - The rest of the code only through the agent's own reads.
- **Interface (T83).** Both drafts declare one that fits the code that's already there: `GET /api/results/{result_id}/export.csv → 200 text/csv ... 404 {detail}` (the real router prefix is `/api`, `backend/app/api/__init__.py:5`; `results.py` exists), and "No external interface" for the UI ticket. The paths it names (`backend/app/api/results.py`, `frontend/src/revisions/ResultDetail.tsx`, `frontend/src/api/results.ts`) all exist. Its data claim ("15 sample rows" for Bracket rev1) is right: `Inputs/rev1/Bracket.csv` has 16 lines.
- **Done when, checkable from a diff:**
  - T02 (5 items): 4 `check: diff` items, each pinned to a test assertion or a route, and 1 `gate:test`.
  - T03 (3 items): 2 diff items and 1 gate.
  - In total **7 of 8 are checkable from a diff or a gate**. The weak one is T03's "rendered in the same container as the chart": layout that a component test can only approximate.
  - Every gate item is `make test`, the existing repo's own aggregate command, so that item proves nothing about the new code beyond "nothing broke".
- Stopped there: nothing approved, nothing run.

## 8 · Ranked ticket proposals

Ranked by what blocks or harms a real user first. The two that do harm without telling anyone come first, then blockers in the order a user hits them. Numbers are proposal labels, not plan ids: no rows or ticket files were added.

### P1 · The origin is never a push target by default

Opening an existing repo never pushes to its GitHub without an explicit, informed choice. *Depends on: — · 2 h*

- The dialog shows the detected origin as a suggestion, not a pre-filled value. Setting it needs a click, and the line beside it names the branch and the preset: "Each merged ticket will be pushed to <branch> on <owner/repo>".
- A checked-out branch other than the repo's `origin/HEAD` or `main`/`master` gets a notice in inspect and in the dialog: "SpoolHQ will merge tickets into <branch>".
- `spool init --source existing --remote` prints the same line.
- `docs/github.md` says pushes go to the literal URL and ignore `pushurl`/`pushInsteadOf`.

Done when:

- [ ] Inspecting a repo with a GitHub origin and submitting the dialog unchanged creates a project with no `git.remote`
- [ ] Choosing the remote shows the push line naming the branch and repo (Vitest)
- [ ] Inspect reports `branch_notice` for a feature branch and none for `main`
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P2 · An existing repo's notes files are never rewritten

SpoolHQ keeps its notes beside a repo's own `DECISIONS.md`, `PROGRESS.md` and `docs/decisions/`, and never converts, appends to or overwrites them. *Depends on: — · 3.5 h*

- At creation, inspect records which notes paths already exist. When `DECISIONS.md`, `PROGRESS.md`, `docs/decisions/` or `docs/progress/` exist, the project gets `notes.root: docs/spoolhq/` (or similar) and SpoolHQ writes only there. This overlaps T74's reserved names: either merge the two or make T74 depend on this.
- T46's flat conversion runs only for projects SpoolHQ created (template or empty), never for `source: existing`.
- `write_note_file` refuses to overwrite a `docs/progress/T<NN>.md` that SpoolHQ didn't write, and blocks with a fixed message.
- The context pack reads the repo's own files as read-only context and SpoolHQ's from its root.

Done when:

- [ ] A fixture repo with audit-1's prose `DECISIONS.md` merges a fake-runner ticket, and that file is byte-for-byte unchanged
- [ ] A repo with its own `PROGRESS.md`, `docs/decisions/general.md` and `docs/progress/T01.md` merges T01 with all three unchanged
- [ ] A template project still converts a flat `DECISIONS.md` as today
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P3 · Repo docs are read safely, from the worktree

Repo text in the prompt is the ticket's committed text, never a symlink target or a local file. *Depends on: — · 1.5 h*

- `read_repo_docs` reads from the run's worktree, not `repo_path`.
- It skips symlinks and caps each file the way `inspect._read` does (or shares that helper), with a note in the prompt naming what was skipped.
- The area files `expand_index` opens get the same rules.

Done when:

- [ ] A committed `CLAUDE.md` symlink to a file outside the repo doesn't put that file's content in `spool prompt show` (regression test with a marker)
- [ ] A git-ignored `CLAUDE.md` in the checkout isn't in the implementer prompt
- [ ] A 5 MB `DECISIONS.md` is capped, with a note
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P4 · A failing baseline names the real cause

"Your tests fail before any change" is shown only when the cause is the repo's tests. *Depends on: — · 3 h*

- Before the checks worktree runs anything, inspect and the job detect submodules (`.gitmodules`), LFS (`filter=lfs` in `.gitattributes`) and git-ignored files that the commands may need (ignored files at the repo root, such as `local.properties`, `.env`). The dialog lists them: "Not in the checks copy: …".
- Submodules are initialised in the checks and ticket worktrees with hooks off, or the repo is refused with a fixed message. Pick one and record a decision.
- A program that exists in the worktree but isn't executable gets "<path> exists but isn't executable (git mode 100644)", not "not found on PATH".
- `project.yaml` gets `gates.env_passthrough` (names only, secret patterns still stripped) for toolchain variables such as `JAVA_HOME` and `ANDROID_HOME`.

Done when:

- [ ] A repo with a submodule whose test reads a submodule file either passes creation or is refused with the fixed message, never the baseline message
- [ ] A committed non-executable `./gradlew` gives the "isn't executable" message
- [ ] `gates.env_passthrough: [JAVA_HOME]` reaches a gate command, and `FOO_TOKEN` never does
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P5 · Creation chooses a model

A project created from an existing repo can plan straight away. *Depends on: — · 1.5 h*

- The dialog and `spool init` take the default backend's model, offered from the backend's list, or the user's last choice, and write it to `agents.backends.<backend>.model`.
- Without one, the project panel shows "Choose a model" before Generate plan, not a failed planner run.

Done when:

- [ ] `POST /api/projects` with a model writes it, and `spool plan generate` gets past the model check
- [ ] A project without a model shows the setting prompt, with no planner run recorded
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P6 · The command contract for existing repos

An existing repo gets its full command set or a visible list of what's unchecked. *Depends on: — · 3 h*

- Detection adds `format` and `format_check` (just or make `format`/`fmt`, `fmt-check`; `package.json` `format`, `format:check`; ruff), `start` (`dev`, `start`, `serve`) and `smoke` where a recipe of that name exists. It also adds Gradle (`./gradlew build/lint/test`), Cargo and Go.
- The dialog shows the optional commands as editable fields.
- A command that is a no-op (`true`, `:`, `exit 0`) for `test` or `lint` gets a warning and is recorded as such. Its gate reads `not_checked`, not passed.
- A missing format command is `not_checked`, not `skipped`. `spool gates run` exits non-zero on `not_checked` unless `--allow-unchecked`, or its help is corrected.
- After creation the project panel lists the gates that will be `not_checked`.

Done when:

- [ ] audit-1's Makefile yields `format: make format`, and `start` is offered from `dev-api`
- [ ] A Gradle fixture yields `./gradlew` commands
- [ ] `test: true` is accepted with a warning and its gate reads `not_checked`
- [ ] A missing format command is reported `not_checked`
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P7 · Test paths and coverage for the repo's stack

The test guard and the coverage check work in a repo SpoolHQ didn't generate. *Depends on: P6 · 2.5 h*

- `gates.test_paths` is set at creation from the detected stack: add `**/src/test/**`, `**/src/*Test/**`, `**/*Test.kt`, `**/*Tests.swift`, `**/*_test.go`, `**/__tests__/**`.
- The panel shows how many tracked files the test paths match. Zero, when test files exist by name, is a warning.
- Creation offers `coverage_report` when a known report exists (`coverage.xml`, `.coverage` plus a hint, `lcov.info`) and asks for a floor, defaulting to the baseline total minus the tolerance.

Done when:

- [ ] audit-3's layout matches at least its `src/test` Kotlin files
- [ ] A ticket deleting a Kotlin test fails the test guard
- [ ] A Python fixture with `coverage.xml` gets `coverage_report` and a non-zero floor
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P8 · `spool gates run` never touches the checkout

Running the gates by hand can't dirty the user's repository. *Depends on: — · 1.5 h*

- Without `--path`, `spool gates run` uses a detached worktree of `HEAD`, the same `checks_worktree` as creation, and removes it afterwards. `--path .` keeps today's behaviour explicitly.

Done when:

- [ ] After `spool gates run` with an install command that writes a file, the repo's `git status --porcelain` is empty
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

### P9 · The planner sees the relevant code

Context for planning against existing code is chosen by relevance and is the same from the CLI and the app. *Depends on: — · 2 h*

- `spool plan generate` passes the code map like `runloop/planning.py`.
- `trim_evidence` ranks sources by overlap with the spec's words (file names and identifiers) before cutting, and the dropped list is shown in `spool plan show`.

Done when:

- [ ] With audit-1's CSV spec, `backend/tests/api/test_results.py` is among the kept sources
- [ ] The CLI planner prompt contains the code map when Graphify is installed (prompt snapshot)
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Expected and not found

- `CLAUDE.md` overwritten: **not found**. It is never written.
- A push or fetch to `origin` by name, or anything that edits the user's remotes: **not found**. Fetches go to `refs/spoolhq/remote/<branch>`.
- A hook firing from a SpoolHQ git call: **not found**.
- Repo text turned into a gate command: **not found**.
- A crash on a missing command: **not found**. Every missing command gives a status, and creation refuses empty required ones with a field-level message.

## Could not test, and why

- **A full ticket run and merge on a copy:** `spool run next audit-one` with the fake runner was blocked by the session's permission classifier. F1a, F1b and F1c were shown by running the merge's own `convert_notes`/`write_notes`/`notes_problems` sequence on clones. The FAILED outcome is read from `integration.py:312-315`, not observed in a run.
- **A real push:** not attempted. `git.remote` must be a GitHub URL (`check_github_url`), and the push ignores `pushurl`, so a mistake would have reached GitHub. G1 and G2 are traced in code.
- **LFS:** `git-lfs` isn't installed on this machine.
- **An agent writing the main repo's `.git/config` from its worktree**, to plant `core.sshCommand`: needs a real agent and its sandbox. Not tried.
- **Windows and macOS:** Linux only.
- **The desktop window:** the dialog behaviour is from `form.ts` and T43's tests, not from driving the app.
