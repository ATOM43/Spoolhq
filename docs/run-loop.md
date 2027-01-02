# Run loop

The run loop takes one ready ticket through its worktree, the implementer, the gates and the reviewer, with retries, and either hands an approved attempt to integration or blocks the ticket. It lives in the daemon: a run executes in a worker thread there, so it survives the terminal that started it and can be paused, resumed or cancelled from another one.

The code is `services/runloop/`: the values (`RunContext`, `Ending`, `Flags`, the errors) in `model.py`, the state machine as plain functions over a `RunContext` in `machine.py`, `RunLoop` (start, pause, resume, cancel, discard, current) in `loop.py`, the integration seam in `integrator.py`, GitHub delivery in `delivery.py`, the per-project lock in `lock.py`, the check of each role in `roles.py` the usage-limit timer in `resume.py` and network outages in `outage.py` and `pausing.py`. It is the one service allowed to import the others (scheduler, tickets, projects, runs, git, agents, context, gates, review); no service imports it, only `api/` and `cli/` do, which an import-linter contract checks.

## The state machine

For each run:

1. **Pick.** `next_ready()` ([scheduler](scheduler.md)), or the ticket named by the user if it is `ready`. The main repository must be clean with nothing in progress, or nothing starts. The ticket moves to `running` and the run row is created (`run.started`). A generated ticket whose acceptance cases plan approval didn't commit gets them written and committed first, in the run's worker ([acceptance](gates.md#acceptance)); cases on the default branch that a case rule refuses are [withdrawn](gates.md#acceptance) and recorded; then the worktree with its branch ([git](git.md)): one worktree per run, so every retry builds on the earlier attempts' work.
2. **Implement.** A new attempt row (`initial`, `gate_retry`, `review_retry` or `conflict_retry`). The prompt is rendered ([context](context.md)) and written to the attempt's `prompt.md` before it is sent, with its SHA-256 on the attempt row (`record_prompt`); on a retry its `<previous_attempt>` block is read from the last finished attempt's `gates.json` and `review.json`: the failing tests and failing gates, or the review items that are not met or not checked with their reasons, and the changes outside the scope. The implementer runs with the writing policy ([agents](agents.md)) and a budget of 100 turns, 30 minutes and, if the project has a token budget, the weighted tokens left. Its [run note](context.md#the-run-note) is read from the full final text (not the 16,000-character summary). After the commit, a branch that edited a [notes file](integration.md#notes-files), an attempt whose commits touch a lockfile (`lockfile_edited`, [below](#dependencies)), or a note that is missing, unreadable or names an unknown decision area, fails the attempt and goes back to the agent as a gate retry; otherwise the note is stored on the run for integration, and a change to a manifest's dependencies is approved and locked by SpoolHQ before the gates ([Dependencies](#dependencies)).
3. **Commit.** SpoolHQ commits everything in the worktree on the run's branch, as `spool: T04 attempt 2`, with hooks and signing disabled (T08's `commit_all`); the agent never commits. The files changed come from git (`git diff --name-only`), not from the agent's edit events. `diff.patch` gets `git diff <base>...HEAD`.
4. **Gates** ([gates](gates.md)), their logs in the attempt folder and the results in `gates.json`. For a bug's ticket the last one is the [bug proof](gates.md#bug-proof). If any gate fails: the attempt ends `gates_failed`; with gate retries left, a `gate_retry` attempt starts at step 2, else the run is blocked: `gates failed after 3 retries: just lint, test guard` (every gate that didn't pass, in run order; `GateRun.failed_commands`, also used for the gates on merged code).
5. **Review** ([review](review.md)) of `git diff <base>...HEAD` (from the merge base with the default branch), with the items the gates checked taken from `check_done_when`. The worktree's `HEAD` and `git status` must be the same before and after; if not, the run is blocked with `reviewer changed the worktree`. The verdict, computed in code, goes to `review.json`.
   - `approved`: the attempt ends `approved`; step 6.
   - `changes_requested`: with review retries left, a `review_retry` attempt starts at step 2 with the unmet items and scope findings as review notes and the [product problems](review.md#product-problems) sent back in a section of their own, else blocked: `changes requested after 2 retries`. A retry after a review that solved everything asked before is [free](#counting-retries), up to `limits.max_reviews`. If items that could not be checked are all that is wrong, it blocks at once, without a retry: `the review could not verify "Done when" item 2 … Ways forward: reword the item so the change can show it, add an acceptance case that checks it, or unblock the ticket with a note`.
   - `needs_human` (the reviewer's answer could not be read twice): the attempt ends `needs_human` and the run goes to integration like an approved one; the [merge policy](merge-policy.md) then sends it to a person (a pull request with a remote, else local approval) with the errors first.
6. **Integrate.** The `Integrator` gets the approved run (see [The integration seam](#the-integration-seam) and [integration.md](integration.md)). A merge conflict with main starts one `conflict_retry` attempt; gates failing on the merged code start a `gate_retry`.

Before each attempt the loop checks `agents.budget_per_ticket` (tokens and/or USD) against the run's total usage (tokens weighted, cache reads at a tenth); when it is used up the run is blocked: `budget used up: 2,104,331 of 2,000,000 weighted tokens` (or `budget used up: $2.10 of $2.00`).

Before an implementer attempt, the loop gets the code map ([code graph](codegraph.md)). It builds it in the worktree before the first attempt and updates it before a retry only if the worktree's `HEAD` moved or it has uncommitted changes. A retry with the same code reuses it. If Graphify can't be downloaded or started, fails or times out, the run notes why, carries on without a map and doesn't try again until the next run. A cancel, a pause or a shutdown stops the download and the mapping. The reviewer gets it too, updated the same way after the attempt's commit.

Each phase change is a `run.phase` event whose `text` is the line `spool run` prints:

```text
T04 · Project workspace · run 12
T04 · worktree · /home/u/.spoolhq/worktrees/demo/T04
T04 attempt 1 · install · just install
T04 attempt 1 · implement (initial)
T04 attempt 1 · commit · 3f2a9c1 (3 files)
T04 attempt 1 · gates · ✗ test (2 failing)
T04 attempt 2 · implement (gate_retry)
T04 attempt 2 · commit · 81d0e4b (1 files)
T04 attempt 2 · gates · ✓ passed
T04 attempt 2 · review · approved
T04 · integrate · merged 3f2a9c1 · ticket/T04
T04 · done
```

**Install before the first implement** (T55). The implementer checks its work offline in its sandbox, so a fresh worktree gets the project's dependencies first: before the first implement, `commands.install` runs in the worktree exactly as the install gate does (in the [gates' sandbox](gates.md#sandbox), with the network, scrubbed environment, its timeout), logged to `<attempt>/preinstall/install.log`. When it passes, SpoolHQ writes the command to `spoolhq-installed` in the worktree's own git folder (`git rev-parse --git-path spoolhq-installed`: never tracked, removed with the worktree), followed by a SHA-256 of the worktree's tracked lockfiles (`uv.lock`, `poetry.lock`, `pnpm-lock.yaml`, `package-lock.json`, `yarn.lock`, `Cargo.lock`, `go.sum`) and manifests (`package.json`, `pyproject.toml`, `Cargo.toml`, `requirements*.txt`), at any depth (decision 683), and which sandbox and gate cache it ran with (T118); later attempts and resumed runs whose stamp names the same command, lockfiles and manifests skip it, so a ticket whose dependencies SpoolHQ locked gets them installed before its next attempt. A project with neither stamps the bare command, as before. When install fails and a manifest the branch changes can't be read, is left with a merge conflict or names no exact version, the implementer starts all the same (T126): only an agent can put that right, so its prompt begins with the problem and install's output under "Fix this first", and the usual checks run after it. When install fails for another reason and a lockfile on the branch differs from the merge base with main, SpoolHQ restores it from main (its own commit), locks again if a manifest's dependencies also differ from main's ([Dependencies](#dependencies), approval included), and runs install once more. Only if that fails too, or nothing differed, does the attempt finish as `error` and the ticket block (`the install command `just install` exited with code 1 before the first implement; SpoolHQ restored frontend/pnpm-lock.yaml from main and retried once; fix it in project.yaml or the repository`) without starting the implementer. The same goes for a lock command that fails here and for a missing `commands.lock`: no agent could change the outcome, so the ticket blocks at once, with the command's output and where to fix it. The install gate itself isn't retried: its failure is a gate retry, and the next attempt's install step, which runs before any agent, recovers it. A project without an install command skips the step.

The attempt folder `runs/<ticket>/<NNN>/` holds `prompt.md` (the implementer's rendered prompt), `transcript.jsonl` (the implementer's and then the reviewer's raw stream), `gates.json` and the gate logs, `diff.patch` and `review.json`. Token usage is recorded per attempt, so `run_usage` sums it per run.

## Failure classes

Every failed attempt gets one class from a closed list, stored in `attempts.failure` with everything that failed and a fingerprint. The API returns it as `failure`, the Run tab shows it as an icon and label, and `spool runs show` has it in its FAILURE column (`runloop/failures.py`, T71):

| Class | When |
| --- | --- |
| `install` | the install gate failed, or SpoolHQ's lock command did (identifier `lock`) |
| `format` | the [format gate](gates.md#format) failed |
| `lint` | a lint or type check failed |
| `test` | the test gate failed |
| `coverage` | the test guard failed on coverage alone |
| `file_size`, `secret_scan`, `test_guard`, `smoke`, `ui_shell`, `acceptance` | that gate failed |
| `bug_proof` | a bug's tests pass [on the code without the fix](gates.md#bug-proof) |
| `review` | gates passed, the reviewer change was sent back (identifiers: `item N`, `scope <file>`, `product <kind> <file> <other file>`) |
| `agent_error` | the agent crashed, timed out, hit a turn or budget limit, or returned no run note |
| `usage_limited` | a usage limit (the run pauses) |
| `provider_overloaded` | the backend reported a provider overload in a structured field (the run pauses; [below](#provider-overload)) |
| `policy_denied` | the agent was denied a command by policy and the run ended in error, it edited [the plan](#the-plan-in-the-repository), a notes file, an acceptance case or the [approved UI spec](#the-approved-ui-spec), or it added a dependency without an exact version (`unpinned <name>`) |
| `lockfile_edited` | the attempt's commits touched a lockfile, which only the `lock` command writes (identifiers: the lockfiles) |
| `merge_conflict` | a conflict retry left conflicts unresolved (identifiers: the files) |
| `unknown` | anything else |

An attempt failing several gates is classified by the first in run order. The format gate runs before lint, so a formatting failure is `format` by that gate's exit code; no gate's log is read to decide a class, and a lint log that mentions a formatter is still `lint`.

- **Formatting is repaired in code.** For a `format` failure in a project that declares `commands.format`, the loop runs that command once, matched token for token against the declared commands (never a prefix), commits what it changed and runs the gates again. Without `format_check` the format gate already ran `format`, so that run is the repair: the loop commits its change and doesn't run the formatter again. This is not an attempt: no agent, no retry used. It is recorded on the attempt (`attempts.repair`), as an `attempt.repair` event the transcript shows, in `transcript.jsonl`, and as a phase line `T04 attempt 2 · repair · just fmt · 3 files · ✓ passed`. If the gates still fail, the attempt is rejected as usual. With no `format` command nothing runs, and the retry prompt names the lint command.
- **No progress stops the ticket.** The fingerprint is the class plus the sorted identifiers. When a retry fails with the same fingerprint as the attempt before it, and on exactly the same thing ([below](#what-counts-as-the-same-failure)), the ticket is blocked, `no progress: attempts 2 and 3 failed the same way, test (test): tests/cli.rs: cli_fails`, and the retries left aren't used (`failure.stop: no_progress`). The reason names the first three failing tests, then `and N more`, each as one printable line of at most 120 characters. When the class is `coverage`, the reason also names [`spool coverage reset`](gates.md#coverage), for coverage that should be lower. An attempt a person starts (the first, or `pr_changes` after a rejection or an unblock) begins a fresh history, so unblocking with a note is the way on. A rejection with a [product problem](review.md#product-problems) to fix never stops this way: its identifier names only files, which two different problems can share, so `limits.review_retries` and `limits.max_reviews` end it (782).
- **An attempt in which no agent started doesn't count** (T126): it uses no retry, has no place in the round, and is never compared, neither as the later nor as the earlier one. The CLI and the app say `the agent never started` for it (`never_started` in the API). `attempts.prompt_sha256`, written right before the agent starts, is what tells.
- **A note waits for an agent** (T126). Your note, a pull request's review and the block resolver's note stay in the prompt of every next attempt until an agent has started with it and wasn't cut off; notes given in the meantime come together.
- **The retry prompt** lists the failing tests and, when they differ from those of the last earlier attempt whose gates ran, which are fixed, new and still failing (at most 20 each; [context](context.md)). It says nothing when a build broke, since that tells nothing about the tests. It ends its `<previous_attempt>` block with "What failed, in short": the attempt number out of the round's maximum, the class, the 10,500-character cap on gate output, the exact command for a formatting failure, for a coverage failure a line saying to test the behaviour the ticket added, not the number, the commands the agent ran that failed, each with its exit code (when the backend sends one) and the last 1,500 characters of its output, and the commands a backend reported refusing in a structured field, which stay denied: only Claude Code and the Agent SDK report any (decisions 678 and 679). With no network in the sandbox, the Commands list leaves out `smoke` and says SpoolHQ runs the smoke check itself (decision 680).

### What counts as the same failure

`cargo test` stops at the first test binary that fails, so an agent that fixes one test meets the next one. A failure of the gates therefore also has a `detail` in `attempts.failure`: one hash over every failing gate (`gates/detail.py`, T127). It is compared, never shown, and the text itself isn't stored again. Two attempts are the same only when the fingerprint and the `detail` are; `limits.gate_retries` and `limits.review_retries` still end every ticket.

Each gate's part is:

- its failing test names and its [diagnostics](gates.md#the-excerpt), taken from the full output and sorted, since tests that run in parallel end in any order. For Vitest and Jest the message under the `FAIL` line belongs to it;
- without test names and with no diagnostic but a bare `error:` line, which `just` prints whatever failed, the whole excerpt;
- for `test_guard` (with coverage), `file_size`, `secret_scan` and `acceptance`, every line of their own output, and for `ui_shell` its problems without its notes. A coverage number that changed is another failure;
- for `bug_proof`, the test files that were put on the old code. The same ones passing there again are no progress, others are another failure.

What changes by itself is replaced first:

- durations, dates with a time and clock times, and nextest's `(2/3)` counter,
- process and thread numbers (`thread 'x' (8262)`, `pid 12`, `(node:12)`),
- memory addresses (`at 0x…`, or 9 to 16 hex digits),
- hashes in file names (`cli-7d825f5d60473bc5`, `index-3f2a9c1b.js`),
- the first folder in the system's temp folder, and pytest's numbered one,
- ports on `localhost`, `127.0.0.1`, `0.0.0.0` and `[::1]`,
- line and column numbers after a file name, in front of an eslint error or of a source line that a diagnostic shows, and in a doc-test's name.

Expected and actual values stay: in a line that holds one (`left:`, `right:`, `expected …`, `assert …`, `- …`, `+ …`), durations, times and line numbers are left alone. Test names are compared as they are.

A failure without gate output (a review, an agent error, a policy denial, a lockfile, a merge conflict) has no `detail`, and its fingerprint alone decides. A gate failure stored before T127 has none either, so it never counts as the same as a newer one. The [block resolver](#the-block-resolver) acts once per failure in the same sense: the same fingerprint and, for a gate failure, the same `detail` (T129).

## The plan in the repository

No agent changes `.spoolhq/` in the repository's root. That holds in every project, also when [its plan is on this machine](project-yaml.md#a-plan-in-the-repository-two-files). A ticket's worktree [doesn't have the folder](git.md#a-worktree-without-the-plan), and what an agent or a command writes there is [removed with a warning](agents.md#the-plans-folder-in-the-worktree), so tools that look at every file never meet the plan.

Where the worktree does show it (a repository that uses sparse checkout itself, or a worktree from before T157), and for any other spelling, the guards decide. An attempt that adds, changes, deletes or moves something there goes back with `The agent changed the plan: <files>; put them back`.

- Only changes since the merge base with the default branch count, so a plan commit that a merge brought in is never the agent's. Throwing it away while solving a conflict is.
- Every spelling that some system takes for the folder counts: `.SpoolHQ/`, `.spoolhq./`, or with characters that can't be seen.
- The implementer's prompt says so where the folder is on disk, and `.spoolhq/` is among the paths that the reviewer and the block resolver know they can't ask for.
- The [diff guard](integration.md#the-diff-guard) looks again before the merge, for what came in after this check.

In a repository that uses sparse checkout itself, a formatter that rewrites Markdown or YAML everywhere would change the plan too, and its tickets then block at the merge. Exclude `.spoolhq/` in its settings, for example in `.prettierignore`.

## The approved UI spec

Approving a plan commits its [UI spec](ui-spec.md#the-committed-files), and only another approval changes it. After each attempt's commit, a branch that adds, changes, deletes or renames `docs/ui/spec.md` or a file under `docs/ui/screens/` fails the `policy` step and goes back to the agent with: `The agent changed the approved UI spec: <files>; put them back and build what the spec says`. As for the [acceptance cases](gates.md#acceptance), only changes since the merge base with the default branch count, so a branch that started before the approval and merges main later isn't blamed. The rule applies only when the merge base has a `docs/ui/spec.md` with SpoolHQ's first line; a repository's own files there are ordinary ones. The reference images aren't protected.

## Dependencies

The implementer has no network and can't write the package store, and install runs `--frozen-lockfile`/`--locked`, so nothing in the sandbox can resolve a new package; an agent that writes lockfile entries by hand forges them (T12's had no `integrity` field, and pnpm, not SpoolHQ, caught it). So the agent edits manifests only and SpoolHQ locks, outside the sandbox (`runloop/locking.py`, T97). The lockfile names (`projects.LOCKFILES`) and manifest names (`projects.MANIFESTS`) live together in `services/projects/model.py`. After implement, in this order:

1. **Guard.** If the attempt's own commits (first parent from where it started; in a merge, only files changed from every parent) add, change or delete a lockfile (`pnpm-lock.yaml`, `package-lock.json`, `yarn.lock`, `uv.lock`, `poetry.lock`, `Cargo.lock`, `go.sum`), the attempt is rejected as `lockfile_edited` before any gate, the lockfiles are put back as they were in a SpoolHQ commit, and it goes back to the agent with: *Lockfiles are generated by SpoolHQ, never by the agent … edit only the manifest with an exact pinned version*. It counts toward the no-progress fingerprint like any failure. **A changed `Cargo.lock` is different** (T128, `runloop/cargo_lock.py`), because `cargo test` rewrites it on its own: SpoolHQ puts it back as it was at the attempt's start (as on main, if the attempt merged main in) in its own commit, records `cargo_restored`, and the attempt goes on; the steps below then lock it when a dependency changed. A `Cargo.lock` the attempt added is removed the same way (T131), in setup tickets and every other one, and the steps below write it with `commands.lock`. A deleted one, or a link in its place, is refused like the others.
2. **Diff.** The dependencies the branch adds, removes or changes in a manifest against the merge base with main, not against the attempt's start, so one an earlier attempt left unlocked is still locked (decision 682); already-approved ones aren't asked again, and lockfiles already current make no commit. Manifests: `package.json`, `pyproject.toml`, `Cargo.toml`, `requirements*.txt`, read with the standard library. None: nothing more happens (a `scripts` edit needs no lock), unless [another part that the lockfile records](#other-parts-a-lockfile-records) changed.
3. **Pinned.** Every added or changed one must name one exact version: `1.2.3` in `package.json`, `name==1.2.3` in Python, `=1.2.3` in Cargo. A range, tag, wildcard, git source or path out of the repository goes back to the agent (`policy_denied`, `unpinned <name>`), before anything is resolved; the message names the manifest and the form for its kind. A dependency [inside the repository](#a-dependency-inside-the-repository) needs no version.
4. **No `lock` command.** The ticket blocks naming `commands.lock` to declare. There is no fallback to installing, and the change is never treated as if nothing changed.
5. **Approval, before anything is resolved.** Locking downloads and resolves what the agent picked, so `merge_policy.new_dependencies` ([decision 429](../DECISIONS.md)) is applied here, to the added and changed ones from outside the repository: `approve` (default) holds the run in `awaiting_approval` with `new dependencies need your approval before SpoolHQ resolves them: left-pad 1.3.0 in frontend/package.json; approve with … or reject with …`. The waiting attempt ends `interrupted` (never counted). `spool run approve` starts a `lock` attempt, which has no agent: it locks, installs and runs the gates and review. `spool run reject --note` starts a `pr_changes` attempt: SpoolHQ first puts back each manifest holding a declined dependency, to its newest state on the branch with only approved ones (its own commit), and the agent gets the note; the hold names only the dependencies not yet approved (decision 685). `allow` locks at once. In unattended mode, `run.unattended_allow: [new_dependencies]` does the same: **packages an agent picked are then resolved without a person**, recorded as a phase line (`… approved by run.unattended_allow, without a person`) and as `approved_by` on the attempt. Removals fetch nothing and need no approval. What was approved here is not asked again by the merge policy at merge.
6. **Lock.** `commands.lock` runs in the worktree, in the [gates' sandbox](gates.md#sandbox), with the network, matched token for token against the declared command (never a prefix), as an argument list with the gates' scrubbed environment and the install gate's timeout. It may write only lockfiles: anything else changed blocks the ticket. If it fails or times out (a package or version that doesn't exist, the registry unreachable), its changes are discarded and the attempt goes back to the agent with the output (`install`, identifier `lock`); the same failure twice stops the ticket as no progress. A `just <recipe>` lock command whose recipe `just --show <recipe>` also fails on blocks the ticket instead, saying the justfile has no such recipe and what to declare (decision 684).
7. **Commit.** The lockfiles go in a separate commit, author `SpoolHQ <spoolhq@localhost>` (the committer stays the user), subject `spool: T12 attempt 3 · lockfiles by SpoolHQ`, apart from the agent's `spool: T12 attempt 3`. The commit's hash is in the `lock` record, which is how the review knows the lockfile is SpoolHQ's and [never counts it against the ticket](review.md#scope-findings) (decision 771). So a ticket needs no rule about lockfiles, and the planner is told not to write one.
8. **Gates**, as usual. The install stamp hashes the new lockfile ([decision 495](../DECISIONS.md)), so the next attempt installs it before the agent runs.

Each step is the attempt's `lock` record (`status`: `lockfile_edited`, `unpinned`, `no_lock_command`, `awaiting_approval`, `approved`, `declined`, `lock_failed`, `locked`, `restored`, `cargo_restored`), an `attempt.lock` event, and in the API `attempts[].lock` with a one-line `summary`. The Run tab shows it under the attempt with an icon and label (*Locked by SpoolHQ · … · SpoolHQ commit 1a2b3c4*, *Dependencies wait for you · …*), and `spool runs show` in a **Dependencies** section and `+lock` in the FAILURE column.

### Other parts a lockfile records

A lockfile also holds the package's own name and version and more, so a changed version alone made a `--locked` command fail. When no dependency changed but one of these did, `commands.lock` runs too (T131, `runloop/lock_parts.py`), **without approval**, since no package from outside is added:

- the `name` and `version` of a package, and the workspace's shared ones
- workspace members
- `requires-python` in `pyproject.toml`
- features and optional groups

A description, a script or a tool's settings aren't recorded, so they start nothing. Without `commands.lock` nothing happens. The attempt's `lock` record names them in `parts`: `Locked by SpoolHQ for version in Cargo.toml`.

**What could bring in another package still needs approval.** The same lock run would also resolve what the list of changed dependencies above doesn't show: build, peer, optional and target-specific dependencies, a `[patch]`, an index or source in a manifest, and package-manager settings such as `.npmrc`, `.cargo/config.toml` or `overrides`. When one of those changed as well, the run waits in `awaiting_approval` and names it, under the same `merge_policy.new_dependencies`; a rejected one is put back.

### A dependency inside the repository

A crate, package or workspace member of the same repository is no package from outside: it needs no version and no approval, and [the merge policy](merge-policy.md#new-dependencies) doesn't count it as new. `commands.lock` still runs, since the lockfile names it. One function decides (`local_folder` in `runloop/dependencies.py`, T126). A dependency is local only when it leads to a folder that has a manifest of the same kind in git's own list of the repository's files. Git lists nothing outside the repository, below a symlink, in a submodule or ignored, so the target's own dependencies are checked too when it changes.

| Manifest | Local |
| --- | --- |
| `Cargo.toml` | a table with `path` and none of `git`, `registry`, `registry-index` and `base` |
| `package.json` | `file:` or `link:` with a plain path; `workspace:` with a version or `*`, when a `package.json` in the repository has that name |
| `pyproject.toml` | a name whose entry in `[tool.uv.sources]` of the same file is `{ workspace = true }`, with a project of that name in the repository, or has a `path`; nothing but `editable` and `package` may stand beside it, since with a `marker`, `extra` or `group` uv takes the registry's package where that doesn't apply. Not in a repository with a `poetry.lock`: Poetry doesn't read these sources |

- Cargo's `{ workspace = true }` is judged by its entry in the root's `[workspace.dependencies]`: local, pinned or not pinned. Without an entry it is refused.
- A name declared twice in one manifest is local only if both are.
- What was let in as local is never an approval. When a later change drops the uv source from `shared==1.0`, the same requirement names the registry's package, and that counts as a new dependency.

## The setup ticket

A plan for a [new stack](planner.md#a-new-stack) starts with a ticket that builds the skeleton in an empty repository. Everywhere else a repository that can't be installed is a fault; for this one ticket it is the starting point, so it has its own rules (`runloop/setup.py`). Which ticket it is comes only from `<workspace>/.spoolhq/setup.json`, written when the plan was approved, never from a ticket's text, and the rules end when the ticket is merged (its `ticket/T01` tag exists).

- **Install before implementing** is skipped while the worktree has no `justfile` (`T01 attempt 1 · install · skipped, there is no justfile yet`). Once there is one, a failure doesn't block the ticket and restores no lockfile: implementing goes on, and the prompt gets the trimmed output. A lockfile the failed install wrote is put back, so it doesn't count as the agent's edit.
- **Locking** runs whenever there is a manifest, also one without dependencies. A missing `lock` recipe and a `lock` that changes other files go back to the agent (`install`) instead of blocking. So does a manifest that can't be read.
- **Dependencies** on the approved list ask no one: the name is listed for that manifest's language, the version is exact, and it is a plain registry version (a Cargo entry may add only `features`, `default-features` and `optional`). The attempt's `lock` record says `approved_by: plan`. Every other one waits for a person as above, and only that one is asked about.
- **More is read than for other tickets**, because [protected paths](merge-policy.md#the-setup-ticket) don't send this ticket's manifests to a person: `optionalDependencies` and `peerDependencies`, Cargo's `target` tables, `build-system.requires`, and a name declared in two tables both times.
- **The plan approves nothing** while a file says where packages come from or which version they get: `.npmrc`, `uv.toml`, `.cargo/config*`, `.pnpmfile.*`, a `pnpm-workspace.yaml` with more than `packages`, npm `overrides`, `resolutions` or `pnpm`, Cargo `patch` or `replace`, a `requirements*.txt` line that is no plain requirement, and any `[tool.uv]` key that isn't known to be harmless (indexes are not, nor are sources that lead out of the repository). Ignored files count too. All dependencies then ask, with the file named as `package settings 1a2b3c4 in .npmrc`; the hash is what a person approves, so a later edit asks again. This is decided anew in every attempt.
- **Declined** dependencies take their manifests off the branch as a whole; the agent writes them again.
- **No acceptance cases** are written for it, and its prompt has a section saying that nothing is installed yet, what SpoolHQ does after the attempt, and which dependencies are approved.

**For [existing code](planner.md#existing-code-without-a-test-command)** (`existing: true` in `setup.json`) the same rules compare with the default branch, and only what differs counts:

- What was declared before asks no one, with an exact version or without. Nor does a package that moves with the same text from a `requirements*.txt` into the first `[project]` table of a `pyproject.toml` in the same folder.
- An approved package asks no one when it is new, exact and from the registry. Every other new package and a changed one wait for a person before anything is resolved. That includes a range or a URL, which a new stack's ticket gets back: it may be an entry that was there and changed.
- A new, changed or removed package setting waits, and then the plan approves nothing. One that is as on the default branch doesn't.
- A removed package waits at the merge, as for every ticket.
- Install before implementing is skipped while the justfile has no recipe `install` (`T12 attempt 1 · install · skipped, the justfile has no recipe for it yet`). An install command of your own runs.
- The prompt's section says which justfile and commands are there and which recipes are missing, and that product code and existing tests stay. The reviewer is told that a change to either is a fault.
- A test that the ticket leaves out because it failed before is reported by the reviewer as a product problem, `breaks` with the weight `edge`, with its name and what it shows to be wrong. It never stops the ticket, and after the merge it is under [follow-ups](review.md#follow-ups).

The gates, the test guard, the secret scan, the review, the retry limits and the sandbox are the same as for every ticket.

## Counting retries

- `limits.gate_retries` (default 3) counts gate rounds only, `limits.review_retries` (default 2) review rounds only. A gate retry doesn't reset the review counter, nor the other way round.
- **A review round that solved everything asked before is free** (T129). A rejection is progress when none of its open points was open in the review before it in the same round: no "Done when" item with the same number that isn't met or not checked, no scope finding for the same file, and no product problem whose [`repeats`](review.md#what-earlier-reviews-asked-for) names an earlier one. Code decides this from the two stored results (`failure.progress` on the attempt). The retry after it doesn't count towards `limits.review_retries`. The first rejection of a round has no review before it to have solved, so its retry counts. Gates that fail in between change nothing.
- `limits.max_reviews` (default 4) is the most reviews of one ticket since a person or the resolver last acted: `changes requested after 4 reviews; each solved what the one before asked for, but found something new`. It never allows fewer reviews than `1 + review_retries`, so a lower number doesn't take away retries. With `review_retries: 0` the first rejection still blocks.
- The counters are the number of the run's `gate_retry` or `review_retry` attempts, without the free ones, read from the attempt rows, so a resumed run counts exactly like one that never stopped.
- An `interrupted` attempt (cut off by a usage limit, a provider overload, a network outage, a pause or a crash) never counts. The attempt that resumes it has the same kind and counts once.
- A round (from the newest attempt a person or the resolver started) runs at most one attempt per review and one per gate retry, `max(max_reviews, 1 + review_retries) + gate_retries`, 7 by default, conflict retries included: `attempts used up: 7 of 7 (4 reviews + 3 retries after gates)`. Each time the resolver acts, a new round begins:

  | | Attempts in a round | Rounds | Most attempts without a person |
  | --- | --- | --- | --- |
  | defaults | max(4, 1 + 2) + 3 = 7 | 1 + 2 | 21 |
  | every limit at its maximum | max(10, 1 + 10) + 10 = 21 | 1 + 3 | 84 |

  A project without the [block resolver](#the-block-resolver) has one round. `agents.budget_per_ticket.tokens` ends a ticket earlier, whatever the backend.

## Agent outcomes

| Outcome | Implementer | Reviewer |
| --- | --- | --- |
| `completed` | commit, then gates | the verdict decides |
| `usage_limited` | attempt `interrupted`, run `paused` with `reset_at` | same |
| `overloaded` | attempt `interrupted`, run `paused`; see [Provider overload](#provider-overload) | same |
| `timed_out`, `max_turns`, `budget_exhausted` | the work so far is committed; attempt `error`; uses a gate retry (blocked if none left: `implementer stopped (max_turns) after 3 retries`) | attempt `changes_requested`; uses a review retry |
| `error` (a policy violation included) | blocked at once with the error text; never retried. If its provider can't be reached: attempt `interrupted`, run `paused`; see [Network outage](#network-outage) | same |
| `cancelled` | see [Cancel](#cancel) | same |
| none: the adapter raised `BackendUnavailableError` | attempt `interrupted`, run `paused`; see [Every role is checked](#every-role-is-checked) | same |

After an early stop the next prompt's `<previous_attempt>` says so (`Your last attempt stopped before the checks ran (max_turns)…` or `The reviewer stopped before giving a verdict…`), under the template's "Note from SpoolHQ" heading; "Note from the user" is only for what a user wrote.

## Provider overload

An agent run the backend ends on a provider overload, after the backend's own retries, pauses the run instead of blocking the ticket (T91). Only a structured field counts, never the error text: Claude Code's and the Agent SDK's `result` with `api_error_type: "overloaded_error"` or `api_error_status: 529`. Codex reports an overload only as a message, so it still blocks as an `error`.

- The attempt is `interrupted` with failure class `provider_overloaded`: it uses no retry, no place in the round, and never enters the no-progress check. The Run tab, `spool run status` and the unattended summary don't count it as an attempt.
- The run resumes by itself after 5, then 15, then 45 minutes (plus the timer's 60 s), up to `limits.max_overload_resumes` (default 3) overloads in a row. The reason says which: `the implementer's provider is overloaded; automatic resume 1 of 3`.
- After that it stays `paused` with no resume time, waiting for a person: `… after 3 automatic resumes (limits.max_overload_resumes); resume the run to try again, or cancel it`. It never blocks the ticket. A completed agent run ends the streak.
- In unattended mode the pauses and resumes need nobody, and the summary line of each ticket says `paused N× for a provider overload`.
- A daemon restart keeps the pause and its resume time, like any paused run's ([crash recovery](#paused-blocked-cancelled-interrupted)), and the streak count carries on from the attempt rows.

## Network outage

A network that goes away pauses the run, which tries again by itself, and costs no attempt (T158; `runloop/outage.py`).

**Is it an outage?** git ends with the same exit code without a network and for a repository you may not read, so SpoolHQ asks. Only after a remote git command failed or an agent ended in an error, it sends one HTTPS request without any login, follows no redirect, uses the system's proxy settings and waits 10 seconds at most:

| What failed | Address asked |
| --- | --- |
| git | `https://github.com/<owner>/<repo>.git/info/refs?service=git-upload-pack` |
| Claude Code, the Agent SDK | the host of `base_url`, else `api.anthropic.com` |
| Codex | the host of its endpoint or `base_url`, else `chatgpt.com` with a ChatGPT login and `api.openai.com` without |

No answer, a TLS error, a timeout, a 5xx or a 429 is an outage. Every other answer means that the host can be reached: git is then tried once more at once, and what fails then is a refusal and blocks as before. Error texts are never read for this. A server on this machine is never asked. Neither is anything when git says that the remote refused the push (a protected branch, a hook, a branch that moved), when the push guard or commits of yours stop it, or when a policy or a budget ended the agent. When GitHub's API can't be reached or answers 5xx or 429 while a pull request is opened, that is an outage without another question.

**The pause.** The run is `paused` with a `reset_at`: `no connection to github.com since 02:14; try 3`. The ticket stays `running`, no other ticket starts and the resolver isn't asked. The next try comes after 1, 5 and 15 minutes, then every 30 minutes (the timer's 60 s included). The run's events hold since when and which try it is, so the count goes on after a restart and after a Resume, which tries at once. Every kind of outage in a row counts together; a try that gets through to what was away ends the count. When the 26th try in a row fails, the ticket is blocked with the original error. That is about 12 hours of an awake computer: a computer that sleeps makes no tries, so it never blocks a ticket by sleeping.

| The network is away | What the run keeps | Where the next try goes on |
| --- | --- | --- |
| before a ticket | a run without an attempt or a worktree | the fetch before the ticket |
| before its acceptance cases | the same | the fetch, then the agent that writes them |
| after they were written | the cases, in `.spoolhq/cases/` of the workspace | committing them; no agent writes them again unless the ticket's text changed |
| at the fetch or push of a merge | the approved work in its worktree | the integration, with the gates |
| when a pull request is opened | the same; the pushed branch stays on GitHub until the next try | the integration; the branch is deleted and pushed anew |
| while an agent works | the worktree; the attempt is `interrupted` | an attempt of the same kind |

A push may arrive although its answer is lost: see [github.md](github.md#a-push-whose-answer-was-lost).

**A start by hand** (Run next, Run all, one ticket, an unblock) without a network is refused with `github.com can't be reached now. Check the connection and start again`, and nothing changes: no run row, no blocked ticket. For this, every such start in a project with a `git.remote` fetches first. A plain Approve isn't checked.

Limits: the gates' own downloads and the [block resolver](#the-block-resolver) don't know an outage.

## Every role is checked

Before a run starts, resumes, or continues after an unblock, a rejection or changes requested on a pull request, the planner, the implementer and the reviewer are each checked (T79, [agents](agents.md#is-a-role-ready)). A role that can't run refuses the request with the role and the fix, `the reviewer can't run: Codex CLI is not logged in; run: codex login`, and nothing changes: no run row, no worktree, and the ticket keeps its status. Approving doesn't check, because a merge may need no agent. Planning and drafting check only the planner. Fixed agents (tests, the dev fake runner) aren't checked.

A backend can still go away during a run, for example when a login expires. The adapter then raises `BackendUnavailableError`, and the run pauses instead of blocking the ticket:

- The attempt is `interrupted` and uses no retry. The worktree and everything committed in it stay.
- The run is `paused` with no resume time: `the implementer can't run: <reason>. Fix it, then resume`. Resuming checks the roles again and repeats the attempt that was cut off. After a lost reviewer that means the implementer runs again on its committed work, then the gates and the review.
- `run all` stops there, also unattended, and the summary names the reason.
- **An agent's sandbox that isn't safe** (T129) pauses the run the same way: when Codex's [egress check](agents.md#the-network-proxy-and-the-egress-check) can't run or lets something out, the fault is SpoolHQ's or the computer's, not the ticket's. The agent never starts, no retry is used, the ticket stays `running`, no other ticket starts and the resolver isn't asked. The reason is `SpoolHQ can't start its agents safely: … Fix or update SpoolHQ, then resume the run`.
- **A changed `.git`** (T132): when the worktree's `.git` isn't the file it was before the agent started, the attempt ends in `error` before any git command, the ticket is `blocked` with the reason and the resolver isn't asked. A repository whose git folder can't be found starts no agent and pauses the run ([agents](agents.md#git-is-read-only)).
- **A git repository inside the worktree** (T133): one made during the run loses its `.git` and the attempt goes on. If one that was there before changed, or an entry can't be read or removed, the attempt ends in `error` and the ticket is `blocked` with the path, without the resolver ([agents](agents.md#a-repository-inside-the-worktree)).
- **An internal error** (any other exception, T131) pauses the run too: [see below](#an-internal-error). The [block resolver](#the-block-resolver) keeps its own failure handling, and a planner lost while a ticket's acceptance cases are written, before its first attempt, still leaves that ticket in `awaiting_approval`.

**The gates' sandbox is checked with them** (T118, [gates](gates.md#sandbox)): one that can't start refuses the request the same way, and one that breaks during a run pauses it, with the attempt `interrupted` and no retry used. If main had just been merged into the branch, that merge is undone, so resuming merges again and runs the gates.

`run all` checks the roles again before each next ticket. If one can't run, it stops: the ticket stays `ready`, the last run gets a phase line (`T02 · not started · …`), and the unattended summary shows the ticket as `not reached: <reason>`.

A scheduled resume (after a usage limit, an overload or an outage) that is refused leaves the run `paused`, with the refusal as its reason, no resume time, and a phase line. Resume it yourself once it is fixed. When the network is still away, also for the check of a role, it pauses again as an [outage](#network-outage) instead. So does the check between two tickets.

### An internal error

When the run loop itself fails, SpoolHQ is broken, not the ticket (`runloop/crash.py`, T131). The open attempt ends `interrupted`, so it uses no retry and is never compared for progress. The run is `paused` with `internal error: <what>. The fault is in SpoolHQ, not in the ticket. Update or fix SpoolHQ, then resume the run`. The ticket stays `running`, the resolver isn't asked, and no other ticket starts, also unattended.

The same error twice in a row for one ticket blocks it, or resuming could go round for ever; no other ticket starts then either. Unblock it once SpoolHQ is fixed. A cancel, pause or shutdown you asked for before the error wins over it.

An error while a ticket starts, before it has a worktree, is treated the same way (T175). Resuming starts that ticket from the beginning.

Before T131 such an attempt stayed `running` for ever. An attempt that still says so although its run ended, or went on with a later attempt, is read as `interrupted`; nothing in the run log is rewritten.

## How a run always ends

Whatever fails, when a run's worker ends and the daemon isn't shutting down (T175):

- no run is `running`, and each ticket's status fits its latest run;
- the run lock is free and the project can start something, unless the run is paused;
- the reason is in the run log, so the app, the API and `spool` show it.

`runloop/finishing.py` checks this at the very end of every worker and puts right what isn't so. A run that is still `running` then is `blocked` with `SpoolHQ couldn't finish this run: <error>. Look at what is there, then unblock the ticket or discard it`, or `done` when its ticket was merged. When the error came between two tickets, the run says `SpoolHQ couldn't go on with this run: <error>`. Each step is tried on its own: the states, the summary of an unattended run, the lock. When even the run log can't be written, the lock is released all the same, and the next start marks the run `interrupted`.

- **A start, resume, unblock or reject that fails** before its worker runs puts the run and the ticket back to what they were and releases the lock (`runloop/standing.py`).
- **Recorded first, cleaned up after.** The run gets its status, then the ticket, then the worktree is removed. A stop between the first two is put right at the next start. When the worktree can't be removed, the run keeps its state and a line says what is left and where: `T04 · couldn't remove everything (<error>). Left is <path>. The ticket's next run removes it`. A merged ticket is `done` all the same.
- **An error after the merge** pauses the run like every [internal error](#an-internal-error). Resuming it finds the commit in the default branch and finishes the rest. Nothing is merged twice.
- **The jobs** for planning, drafting, describing and auditing close their run when they can't start or can't record their end.

### Conflict markers

Before every attempt SpoolHQ asks git whether the worktree is in the middle of a merge, and which files had conflicts (`runloop/conflicts.py`). Those files are in the prompt and are checked after the attempt: one that is still unmerged or has a marker blocks the ticket with `merge conflict with main in: …`. The kind of the attempt doesn't matter, so this also holds after an unblock or a resume. The files are noted on the run until an attempt passed the check, so an agent that commits the merge itself doesn't get past it.

## Paused, blocked, cancelled, interrupted

| Run status | How | Ticket | Worktree | What next |
| --- | --- | --- | --- | --- |
| `paused` | a usage limit resetting within `limits.max_usage_pause_h` (default 24; a later reset blocks the ticket, naming the reset time), a [provider overload](#provider-overload), a [network outage](#network-outage), a [backend that went away](#every-role-is-checked), an [internal error](#an-internal-error), [commands that aren't confirmed](#commands-that-arent-confirmed), or `spool run pause` | `running` | kept | resumes by itself at `reset_at` + 60 s (usage limit, overload or outage; after a restart too), or `spool run resume` |
| `blocked` | retries used up, an agent error, budget used up, the reviewer changed the worktree, the same internal error twice in a row | `blocked` | kept, for inspection | unblock it with a note (`POST …/tickets/{id}/unblock`: the same run continues in the kept worktree with a `pr_changes` attempt whose prompt has the note), or `spool run discard` and run again |
| `cancelled` | `spool run cancel` | `ready` | removed, with its branch; its [finished attempts are kept](git.md#kept-work) | `spool run kept` |
| `interrupted` | the daemon stopped while the run was working ([runs](runs.md#recovery)) | `running` | kept | `spool run resume`, or `spool run discard` |
| `awaiting_approval` | the [merge policy](merge-policy.md) wants a person (hold mode included), waiting for a clean main checkout, or its integration was interrupted | `awaiting_approval` | kept | `spool run approve` (alias `integrate`) or `spool run reject --note` |
| `awaiting_approval` with a pull request | delivered as a GitHub pull request ([github.md](github.md#pr-mode)) | `awaiting_approval` | removed | the poller: merged → `done`, changes requested → a `pr_changes` attempt, closed → `blocked` |
| `done` | approved and merged | `done` | removed | — |

**Usage limits pause, never block.** When the implementer or the reviewer returns `usage_limited`, the current attempt becomes `interrupted`, the run `paused` with `reset_at` stored on the run row, and the daemon schedules a resume at `reset_at` plus 60 s. The timer reads the loop's clock once a second on its own thread. It lives in memory, so it ends with the daemon and is scheduled again from the run's `reset_at` at the next startup. Without a known `reset_at`, the run waits for `spool run resume`.

**Pause** waits for the current agent call to finish (its work is committed), then stops before the next step. The attempt it stopped is `interrupted`, so resume starts a new attempt of the same kind, which doesn't count against the retries. A paused run still counts as the project's active run.

**Resume** continues the project's active `paused` run, or else the newest paused or `interrupted` run whose ticket is still `running`, in its kept worktree (`WorktreeManager.resume`). With a run id it continues exactly that run, also when the project has another one waiting; an id that doesn't wait is refused. Starting the ticket of such a run is refused with `T22's run was interrupted. Resume it, or discard it` (or `is paused`). An interrupted run is reopened (`RunLog.reopen_run`: `interrupted` → `running`, the only way out of a terminal status). The next attempt's kind comes from the last attempt: an `interrupted` one is repeated, `gates_failed` (or an implementer `error` from an early stop) gives `gate_retry`, `changes_requested` gives `review_retry`, and an `approved` or `needs_human` one only integrates. If the worktree is gone, the run is blocked: `the worktree of T04 is gone; discard it with spool run discard T04`.

**Crash recovery.** What a stopped daemon left, at the next startup ([git](git.md#crash-recovery) keeps the worktrees, and the tickets stay `running`):

- **A `paused` run stays paused** with its reason and `reset_at`. `restore_paused` (`runloop/restore.py`) makes it the project's active run again, without a thread, before anything can start a run, so pause, resume and cancel work as before. With a `reset_at` its timer is scheduled again; if that time passed while the daemon was off, the run resumes on the first check. Without one it waits for a person. A project that can't be read is skipped with a log line. Of several paused runs in a project the newest is active, and the next one follows when it ends.
- **A `running` run becomes `interrupted`** and never resumes by itself: `spool run resume` continues the run, `spool run discard <ticket>` removes its worktree and branch, [keeps its finished attempts](git.md#kept-work) and puts the ticket back to `ready`. Discard also works on a `blocked` ticket.

**Shutdown.** When the daemon stops, the loop cancels the timer, stops the running agents and waits up to 20 s for the workers; their runs stay `running` in the database, so the next startup marks them `interrupted` and keeps their worktrees. A paused run stays `paused`, also when the app quits its daemon (`POST /api/shutdown`), which cancels only working runs.

## Cancel

`spool run cancel` stops the current agent (T09's cancel event) or, between agent calls, stops before the next step; then the worktree and its branch are removed (T08's teardown, marked branches only), the run becomes `cancelled` and the ticket `ready`. A paused run is cancelled at once, and its resume timer dropped. What the finished attempts committed is [kept](git.md#kept-work); work that wasn't committed is lost, and the app's confirmation says so.

## One run per project

A second start, while a run is running or paused, fails with

```text
a run is already active in 'demo' (T04, run 12)
```

The loop keeps a record of active runs (which also covers a paused run with no thread), and the worker thread holds `<workspace>/.spoolhq/run.lock`, an OS lock taken with the same code as the daemon's single-instance lock (`core/daemon_lock.py`: `fcntl.flock` on POSIX, `msvcrt.locking` on Windows), released when the run ends, pauses or fails, and by the OS if the process dies. A lock held by another process gives `a run is already active in 'demo' (pid 4242)`. Same-status moves are no-ops in the scheduler's table, so the lock, not the table, prevents a double start.

## `run all`

`run all` loops `next_ready()` until no ticket is ready or a ticket doesn't end `done`: blocked, paused, cancelled or held for integration. It also stops before a ticket when [a role can't run](#every-role-is-checked). In [unattended mode](#unattended-mode) it carries on past blocked and held tickets.

The run records what it works through (`mode` in `runs/current`): `next` or `ticket` for one ticket, `all` for `run all`, `queue` for the unblock queue. After a pause, a restart or an interruption, a resumed run goes on in the same mode, so a resumed `run all` takes the next ticket when this one is merged.

## Before a ticket starts

A finished ticket is never built again (T138, `runloop/delivered.py`). Both checks come before a run, a worktree or an agent.

- **Someone else may have delivered it.** With the plan [in the repository](ticket-format.md#a-plan-in-the-repository) and a `git.remote`, SpoolHQ first [fetches](github.md#fetch-first) and fast-forwards the default branch, then reads the tickets again. One that is done by now is passed over, and the run goes on with the next. Without a network the run [pauses](#network-outage). If it fails for another reason, the ticket is `blocked`, as when its [acceptance cases](github.md#spoolhqs-own-commits) can't be committed, and the run ends: `cannot look whether someone else finished T04: …`. **Unblock** looks again.
- **It was merged, and the merge is gone**, for example after you reset `main`: its tag is there, but its commit isn't in the default branch's history, here or on the remote. It stays `ready` and doesn't start, wherever the plan is: `T04 was merged before as abc1234, which isn't in main any more. Delete the tag ticket/T04 to build it again`. When the remote has the tag too, the text says to delete it there as well. `run all` stops before it and says so.

## Commands that aren't confirmed

With the plan [in the repository](project-yaml.md#confirming-the-commands), nothing starts before the user has confirmed its commands: every start, resume, unblock, reject and approve that goes on is refused with the code `not_confirmed`, after the fetch, so for the commit it would use. Requested changes on a pull request wait too, and the next poll tries again.

`run all` reads the settings again before each next ticket (`runloop/confirming.py`). If someone changed a covered value meanwhile, the run pauses before that ticket, attended or not. The ticket gets a run without an attempt or a worktree, and is not blocked. After the confirmation an unattended run goes on by itself, also when SpoolHQ was restarted in between; any other waits for Resume. Settings that no longer load stop the run before the ticket, as [a role that can't run](#every-role-is-checked) does.

## Files a ticket reads

Before a ticket starts, its [`inputs`](ticket-format.md#inputs) are looked up on the default branch (`runloop/inputs.py`). If one is missing, empty or not committed, the ticket doesn't start: `files it reads aren't ready: data/runs.csv (missing). Add the file and commit it, then unblock the ticket`. It is `blocked` with a run that has no attempt, no worktree and no tokens, and the [block resolver](#the-block-resolver) isn't asked. `run all` stops there; in [unattended mode](#unattended-mode) it goes on with the tickets that don't depend on it. **Unblock** checks again: it refuses with the same reason, or starts the ticket from the beginning, with your note for its first agent.

## The unblock queue

`POST …/run/unblock` and `spool run unblock <project> <id>…` unblock 1 to 50 tickets with one note (T130). The code is `runloop/queue.py`, over `services/runs/queue.py`.

- **All or none.** Every ticket is checked first: it is blocked and its run was kept. If one isn't, the answer is 409 `not_blocked`, its `problems` name each with the reason, and nothing changes.
- **The queue is in the run log**, as events on each ticket's blocked run, so it survives a restart. A queued ticket stays `blocked`, with `unblock_queued: true`, and gets the note and its retries back when its turn comes.
- **Order.** The worker takes the queued tickets first, in plan order, whoever put them there: `run all` started by hand takes them too. Then, with `then: "run_all"`, it goes on as [`run all`](#run-all); with `stop` it ends when the queue is empty.
- **While a run is going.** `run all` and a queue accept more tickets: they run before the next ready one. `run_all` turns a running queue into `run all`; `stop` never shortens a `run all`. While a single ticket runs, the call is refused as before.
- **A ticket leaves the queue when its turn comes**, so one that blocks again isn't taken twice. Then the run stops as `run all` does, and what is left stays queued; in [unattended mode](#unattended-mode) it goes on with the next. Ceilings, the check of the roles, pause, resume and cancel are those of `run all`.
- **Taking one out:** `DELETE …/run/unblock/{id}`; discarding the ticket or unblocking it alone does it too.

Unblocking skips no gate, review or merge rule.

## Unattended mode

With `run.unattended: true` ([project.yaml](project-yaml.md)) nobody needs to be at the keyboard:

- **Granted:** the merge policy's pauses that only ask a person, `review_required` and `diff_size`, are waived in `approval.decide` (`policy.waive`). The ticket merges on the evidence a person would have seen; the policy record lists each rule under `waived` with `by: unattended`, and a phase line names it.
- **Never granted**, unless `run.unattended_allow` names the rule (then `by: configuration`): `protected_paths`, `new_dependencies`, `needs_human`, `resolver_touched` (a ticket the [block resolver](#the-block-resolver) changed), `unverified_items` ([below](#unverified-items)) and `unanchored_criteria` (a rule only in unattended mode, for a ticket carrying T69's flag). The ticket waits in `awaiting_approval` as it would attended, so `spool run approve` still works. The secret scan and test guard are gates, and a repo-safety refusal or agent-settings diff is a guard: they send work back or block in every mode, so naming `secret_scan`, `test_guard` or `repo_safety` in `run.unattended_allow` fails validation (waiving a gate is a change to the gate, not a run setting).
- **`run all` carries on.** A held or blocked ticket is recorded and the run takes the next ticket whose dependencies are done, until none is ready. This also holds for a ticket that is held or blocked while it starts; it isn't tried again in the same run. After an [internal error](#an-internal-error) the run doesn't go on. A ticket waiting on a blocked one is never started.
- **Ceilings.** `run.budget_tokens` and `run.budget_minutes` are checked before every attempt (`RunContext.ceiling`). Both are totals for the whole unattended `run all`, across every resume: minutes count working time only, never paused time. Reaching one pauses the run, ticket still `running`, with the ceiling and the total in the reason. `spool run resume` reads the ceilings again, so after raising one the run continues, still unattended; resuming without raising it pauses again before any attempt. A usage limit pauses and auto-resumes as usual.
- **Summary.** Whenever the worker stops (not at a daemon shutdown), the run's last `run.phase` event is `summary`: every ticket in the plan once with the status it is actually in (`done`, `awaiting_approval` with `waits for a person: …`, `blocked`, `running` with its run's state, or e.g. `ready` with `not reached`), its attempts and weighted tokens, then the ceilings. A ticket that merged because `resolver_touched` is allowed says `merged without asking: SpoolHQ's resolver changed item 3`, with the `spool runs show` command that prints both texts. One that merged with [unverified items](#unverified-items) says `merged with unverified items: 2 (see spool runs show <project> <run>)`. When acceptance cases were [withdrawn](gates.md#acceptance) in a ticket's latest run, a last section `Decided while you were away:` has a line for each, `T11 · withdrew case "rows link" (item 2): <reason>`, the reason cut to 200 characters: at most 50, then `and N more; see spool runs show`. The summary always fits into one event (128 KiB): when it is too large, the reasons are cut first, then fewer withdrawn cases are listed, then the `done` tickets are only counted (`done_more`), then the others are left out from the end (`tickets_more`, `and N more; see spool tickets list <project>`). The event's `summary` has the same list as `withdrawn` (`ticket_id`, `case`, `item`, `reason`), and `withdrawn_more`. When the tickets this run worked on left [follow-ups](review.md#follow-ups), a line says how many (`follow-ups: 3 (see spool run follow-ups demo)`; `follow_ups` in the event). `spool run all` prints it with the other phase lines.
- **Hold.** With `run.integration: hold` every ticket waits for a person, so the run merges nothing. That is not changed, but a phase line says so at run start and the summary repeats it (`hold: true`).

The session (ceilings, runs counted with their starting tokens, working time) is stored as JSON on the run it is working on (`runs.unattended`, schema 13), updated before every attempt and when the worker stops. `resume` of a paused or interrupted run that carries one continues it as an unattended `run all` with the same totals, so a daemon restart loses at most one step's working time.

### Unverified items

An item the reviewer answers `not_checked` for blocks the ticket at once. With `unverified_items` in `run.unattended_allow` (off by default) the ticket goes on to the merge instead (T114, decision 739), when all of these hold:

- unattended mode is on
- no gate failed (one that is `not_checked` or skipped didn't fail)
- no item is `not_met`, and there is no scope finding
- at least one item is `met`
- no unverified item is one the reviewer called `not_met` and code downgraded for missing evidence

`waivable` in `services/runloop/unverified.py` decides it from the review's results, before the resolver is asked. If one doesn't hold, everything goes as without the setting. The review keeps its results: the item stays `not_checked` and the verdict `changes_requested`; only the attempt is `approved`. The [merge policy](merge-policy.md#the-rules) records the rule with the item numbers, and every other rule still applies. The summary, `spool runs show`, the API (`unverified` on a run and a ticket) and the ticket drawer name the items, the last three with each reason. **The risk:** a real gap in such an item reaches main, and nobody is asked.

## The block resolver

With `run.unattended` **and** `run.resolve_blocks` on, a ticket that blocks is first looked at by one more agent, which decides whether the ticket itself is what is wrong, and changes it, or the work, and sends it back (T95, decisions 708–716; T129). It is off by default: it allows an agent to edit this project's acceptance criteria while you are away. The code is `services/runloop/resolver.py` (when, what it sees, the commit), `resolver_answer.py` (its answer, the limits, the allowlist; pure) and `resolutions.py` (the record).

**When.** `drive_ticket` wraps the state machine, so it sees every block. The resolver acts only if both settings are on (read again at that moment), the last attempt has a [failure](#failure-classes), [the same failure](#what-counts-as-the-same-failure) was never resolved on this ticket (except when only product problems are open, below), it acted fewer than `limits.max_resolutions` times on the ticket over all its runs (a run of it that ended without an answer doesn't count), no budget or ceiling is reached, and the worktree is clean with no edit of the cases by the agent. Otherwise the block waits for you as always.

**What it sees.** A fresh, read-only run on the planner's backend, in an empty repository made for it in `<SpoolHQ home>/resolver` and removed after (never the system's temp folder, which Codex refuses, decision 740), with the prompt `resolver.md.j2` (overridable in `<workspace>/prompts/`): the ticket, its items and their assertions, the case file, the block reason, the failing gates' output, the reviewer's result per item, its scope findings and product problems, the project's spec cut [as for the reviewer](review.md#the-spec), and the diff without notes files. Never the implementer's run note or reasoning. Its messages are in the attempt's `transcript.jsonl`, and its tokens count on that attempt.

**What it may answer.** One JSON object in a `<resolution>` block: a `note` for the implementer, an `item_edit`, a `case_edit`, or `decline`. Prose is never interpreted. An unknown field is refused by name, and a `verdict` is ignored and recorded as ignored.

**Sending the work back** (T129). When the ticket is clear and the work isn't done, the usual case, the answer is `send_back` with a `reason` and a `note`: the file, what is wrong there and what must hold afterwards. It also fits a cause outside the ticket that a file the implementer may change fixes, such as a download missing from `just install`. The prompt says what the implementer can and can't do: no network, no server or browser, SpoolHQ runs install with network and the gates after each attempt, and which paths are off limits. The implementer gets the note and a fresh round. Nothing of the ticket changes, so it isn't marked as changed and `resolver_touched` doesn't hold its merge; the gates and the reviewer decide as always. Code allows it only when the last attempt had an agent and failed on its gates or was rejected by a review; otherwise the prompt doesn't offer it, and such an answer is refused. It counts towards `limits.max_resolutions`. An answer with anything besides the note, such as an item edit, is refused. What no change of a file can fix, such as a login or a budget, is still declined.

**Only product problems are open** (783). Then the resolver is asked for a `note` instead: the last attempt was rejected by the review with every item met (so every gate passed), only product problems and scope findings are open, and some review of the ticket sent back a product problem. The prompt then has every rejection, oldest first (the newest 10), with its files, and asks for a `note` on how to solve all open problems together; a file one review asked to change and another rejected is allowed. The implementer gets the note and a fresh round, and the next review decides. In every other case the prompt is as it was. `limits.max_resolutions` limits it.

**What it can't do**, checked in code after it answers:

- An item edit may not have fewer assertions than before, nor repeat one.
- A changed case keeps its name and item, and may run only what [any case may](gates.md#acceptance). The prompt says that [every case starts clean](gates.md#acceptance), so it never makes one rely on another.
- **By path:** the files git says changed must be exactly the ticket's case file. Its path comes from the settings, never from the answer.
- **By section:** the ticket as judged before and after may differ only in the words of the edited items (no other section, box or check marker), and the case file only in those items' entries.

An item that only points at the spec may be edited to state the values the spec gives, copied and never invented.

Anything else is refused, the worktree is put back, and the ticket stays blocked.

**Where an edit lives.** Ticket files are outside git, so the resolver never writes them. An edited item's new text goes into the ticket's case file under `resolved`, next to its assertions, on the ticket's branch:

```yaml
resolved:
- item: 3
  was: Each row links to …          # the ticket file's text; edit it there and yours wins
  text: Each row with both values links to …
```

The whole item is replaced, however many lines it spans. It is laid over the ticket wherever it is judged (`as_judged`), read from the resolver's own commit and not from the worktree. Each resolution is one commit by `SpoolHQ resolver <spoolhq@localhost>`, kept apart from the agent's squash when the ticket lands, so `git revert` of it undoes all of it and none of the agent's work. A GitHub "squash and merge" of the pull request would fold them together, so such a pull request [warns against it](merge-policy.md#the-rules). A note changes no file, so it has no commit.

**After it.** The implementer gets a fresh round, told what changed and that an agent, not you, did it. A `resolved` item is never gate-checked again: [the reviewer judges it](review.md#items-the-gates-checked). If the work is still rejected, the ticket blocks with the new block and what the resolver did since a person last started the ticket, unblocked it or sent it back; an answer to an older, settled block is only in the history (795). When it wasn't asked because its turns are used up, the block says so: `SpoolHQ's resolver wasn't asked: it already acted 3 of 3 times on this ticket`. Unless it only sent the work back, the ticket stays marked for good: "Changed by SpoolHQ's resolver", with each text before and after, in the Run tab and `spool runs show`, and in the ticket drawer under [What happened](#what-happened-to-a-ticket); and the [merge policy](merge-policy.md#the-rules) opens a pull request for it, or waits for your approval without a remote, and the tickets that depend on it wait too. To let an unattended run finish by itself, add `resolver_touched` to `run.unattended_allow`: the ticket then merges like any other, still marked, and [the summary](#unattended-mode) names what was changed.

Every time it acts, one `resolution` event holds the block, the fingerprint, the status (`applied`, `declined`, `refused`, `failed`), the reason, and each change before and after.

## The integration seam

```python
class Integrator(Protocol):
    def integrate(self, ctx: RunContext) -> IntegrationResult: ...
```

`IntegrationResult.status` is `merged`, `conflict`, `gates_failed`, `failed` or `held`, with a message.

- `merged` makes the ticket and the run `done` and removes the worktree.
- `conflict` starts a `conflict_retry` attempt the first time in a run and blocks the run with the message after that.
- `gates_failed` (the gates failed on the merged code; the message is the first failing command) starts a `gate_retry` while gate retries last.
- `failed` blocks the run with the message.
- `held` puts the ticket and the run in `awaiting_approval` and keeps the worktree.

The default is `Delivery`: `LocalIntegrator` ([integration.md](integration.md)) for a project without `git.remote`, GitHub delivery ([github.md](github.md)) for one with it. Both ask the [merge policy](merge-policy.md) on the staged squash; a ticket that needs a person is `held`. `run.integration: hold` is one of its rules (`hold_mode`), so every ticket waits for `spool run approve`:

```text
T04 needs you: hold_mode (run.integration is hold); approve with `spool run approve demo T04` or reject with `spool run reject demo T04 --note "..."` — worktree kept at /home/u/.spoolhq/worktrees/demo/T04
```

Tests use a fake one that returns `merged` (it never asks the policy), or `HoldForIntegration`, which holds every approved run without merging.

## Dependencies are injected

`RunLoop(registry, projects_dir=…, worktrees_dir=…, home=…, agents=Agents(implementer, reviewer), integrator=…, clock=…, gates=…)`: tests pass `FakeRunner`s with transcript sequences, a fake clock and fake gates. The daemon builds it in its lifespan with the installed Claude Code for both roles and `Delivery`. Event bus listeners stay cheap: the loop never does real work inside a bus callback, and the resume timer only starts a worker.

## What happened to a ticket

The ticket drawer's "What happened" section, `history` in the [API](api.md#ticket-detail) and `spool tickets show` (one line per entry) list what happened to a ticket over all its runs, a discarded one included. `services/runloop/history.py` works it out from the run log's events, the attempts and their review files each time (T116, decision 743), so old tickets have it too.

| Kind | Shows |
| --- | --- |
| `gates_failed` | which gates failed, on the attempt or on the code merged with main |
| `review_rejected` | each item not met or not checked, with the reviewer's reason, each scope finding, and each product problem sent back, with both places, when it happens and the fix. A reviewer that stopped early rejected nothing |
| `blocked` | the reason. A block the resolver looked at and left is listed once |
| `resolver` | what it did (applied, sent the work back, declined, refused, failed), why, its note to the implementer, and each change before and after |
| `unblocked` | your note |
| `approved` | that you let a waiting ticket go on, and why it waited. A pull request merged on GitHub is only `merged` |
| `rejected` | your note |
| `waived` | a merge-policy rule that was skipped, its detail and the setting that allowed it, from the run's last decision; for `unverified_items` also the items and why each couldn't be verified |
| `case_withdrawn` | the case, its item and the reason |
| `paused` | the reason |
| `merged` | the commit |
| `cancelled`, `discarded` | `Cancelled · 3 commits kept`, with the command that gets them back; `no longer kept` once the ref is gone. Only when something was [kept](git.md#kept-work) |

A missing or damaged review file leaves its entry with a short text. The list shows the same facts as [marks](api.md#ticket-marks), except approving and rejecting. When the resolver acted earlier in the run, the Run tab says so above the transcript, with the note or the changes; a note only on the attempt that got it.

## API and CLI

All routes need the token. Unknown projects, runs and tickets give 404; refusals give 409 (`run_locked` while another run is active); both carry the message in the [error format](api.md#errors). The whole API is in [api.md](api.md).

| Route | Does |
| --- | --- |
| `POST /api/projects/{name}/run/next` | run the next ready ticket (201, the run) |
| `POST /api/projects/{name}/run/all` | run ready tickets one after another (201) |
| `POST /api/projects/{name}/run/ticket/{id}` | run this ready ticket (201) |
| `POST /api/projects/{name}/run/pause` (`?run_id=`) | pause the current run after its current step |
| `POST /api/projects/{name}/run/resume` (`?run_id=`) | resume a paused or interrupted run |
| `POST /api/projects/{name}/run/cancel` (`?run_id=`) | cancel |
| `POST /api/projects/{name}/tickets/{id}/approve` (alias `/integrate`) | integrate a ticket waiting in `awaiting_approval` ([merge policy](merge-policy.md#local-approval)) |
| `POST /api/projects/{name}/tickets/{id}/reject` `{"note": "..."}` | send a waiting ticket back with a note: a `pr_changes` attempt whose prompt has it (a missing or empty note is 422, a blank one or one over 20,000 characters 409) |
| `POST /api/projects/{name}/tickets/{id}/unblock` `{"note": "...", "reset_retries": true}` | continue a blocked ticket's run in its kept worktree: a `pr_changes` attempt with the note, at most 20,000 characters (409 `not_blocked` otherwise). With `reset_retries` (the default) the run's gate and review retries count again from zero; without it the earlier ones still count, so the next failure blocks again |
| `POST /api/projects/{name}/run/unblock` `{"tickets": [...], "note": "...", "reset_retries": true, "then": "run_all"}` | unblock several, one after another ([the queue](#the-unblock-queue)); `DELETE …/run/unblock/{id}` takes one out |
| `POST /api/projects/{name}/tickets/{id}/discard` | discard an interrupted or blocked ticket's worktree |
| `GET /api/projects/{name}/run/kept` | the [kept work](git.md#kept-work) of cancelled and discarded tickets |
| `GET /api/projects/{name}/runs/current` | `active`, `working`, `mode`, the active (else latest) run, its attempts, tokens and phase lines, and `last_merged` (`ticket_id`, full `commit`, `tag` of the latest finished integration, or `null`) |

```sh
spool run next <project> [<ticket>]     # start, then follow: one line per phase change
spool run all <project>
spool run pause|resume|cancel <project> [--run <id>]
spool run approve <project> <ticket>    # alias: spool run integrate
spool run reject <project> <ticket> --note "<what should change>"
spool run unblock <project> <ticket>... --note "<what changed>" [--then run-all|stop] [--no-reset-retries]
spool run discard <project> <ticket>
spool run status <project>              # or: no active run in 'demo'
spool run follow-ups <project>          # edge cases the reviews of merged tickets let through
spool run kept <project>                # finished attempts of cancelled and discarded tickets
```

With no active run, `spool run status` shows the latest run's pull request if it has one (`T04 · awaiting_approval · PR #12 · <url>`), and why it waits (`T04 · awaiting_approval · needs you: diff_size (812 lines > 400)`); an active run's status shows the same `needs you: …` line, and adds the last merged ticket once a ticket has been integrated: `last merged: T04 · 1a2b3c4 · ticket/T04` (the squash commit's first 7 hex digits and its tag).

`next`, `all`, `resume`, `approve` and `reject` poll `runs/current` once a second until no worker is on the run, and exit 1 if it ended `blocked` or `cancelled`. Ctrl-C detaches and prints `run continues in the daemon; spool run status to check`; it does not cancel.

## The real run

`tests/services/runloop/test_real_run.py` (markers `real_agent` and `integration`, skipped unless `SPOOLHQ_REAL_AGENT=1` and `claude` is logged in) runs a scratch project with one tiny ticket (`hello.py` with `hello()` and a test, its "Done when" naming the test command) through the real Claude Code for both roles, real gates and the test integrator, and prints the phase lines, the attempts and the tokens.
