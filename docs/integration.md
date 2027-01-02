# Integration

When the reviewer approves a ticket, SpoolHQ turns the run's branch into **one commit on the local default branch**, tagged `ticket/<id>`, with the ticket's progress entry and decisions written to the [notes files](#notes-files). With `git.remote` set, the commit is pushed to GitHub before `main` moves, or opened as a pull request: see [GitHub delivery](github.md). What SpoolHQ commits to `main` for the plan, such as acceptance cases, is pushed there too: [SpoolHQ's own commits](github.md#spoolhqs-own-commits).

The code is in two parts. The git mechanics are `services/git/integrate.py`: plain values in, no other service. The orchestration is `services/runloop/integration.py`: `LocalIntegrator`, the journal, the gates rerun, the conflict hand-off and recovery. The journal table and its API live in `services/runs/journal.py`.

## The steps

For an approved run of T04, with `main` as the default branch:

1. **Check the main checkout.** If `main` is checked out there, it must be clean, with no rebase or merge in progress. If it isn't, integration waits (see [A dirty main checkout](#a-dirty-main-checkout)). If the tag `ticket/T04` already exists, the run is blocked: `tag ticket/T04 already exists; delete it or rename the ticket`. With the plan [in the repository](ticket-format.md#a-plan-in-the-repository) it is also blocked when someone else delivered the ticket meanwhile: `T04 was delivered by someone else during this run`. The ticket itself is `done` then.
2. **Journal: `merging`**, with `main_sha`, the commit `main` points at now.
3. **Merge main into the worktree:** `git merge --no-ff --no-commit main` in the run's worktree.
   - A conflict goes back to the implementer (see [Conflicts](#conflicts)).
   - If main had nothing new, there is nothing to merge, and the gates are not rerun: the approved attempt already ran them on this exact tree.
   - Otherwise SpoolHQ concludes the merge with a commit on the run branch (everything in the worktree, but of `.spoolhq/` only what the merge itself brought) and **reruns the gates** in the worktree. Their results and logs replace the approved attempt's `gates.json` and gate logs, which the retry prompt reads. A failure there starts a `gate_retry` attempt, counted against `limits.gate_retries` like any other.
4. **Build the squash commit** in the worktree: detach `HEAD` at the branch tip, `git reset --soft <main_sha>`, apply the [diff guard](#the-diff-guard), ask the [merge policy](merge-policy.md) (its rules include [new dependencies](merge-policy.md#new-dependencies): a name the squash adds to `pyproject.toml`, `package.json`, `Cargo.toml` or a `requirements*.txt` needs a person unless `merge_policy.new_dependencies` is `allow`; a ticket that needs a person stops here: the worktree goes back to its branch and the ticket waits for `spool run approve`), append the `PROGRESS.md` entry and commit. The commit's only parent is `main_sha`. Its tree is the branch tip, minus build junk, plus the entry. The run branch doesn't move, so a retry starts from the same work. **Journal: `committed`**, with the commit's sha.
5. **Advance main.** This is compare-and-swap: it succeeds only if `main` still points at `main_sha`.
   - `main` checked out: it must still be clean and its `HEAD` must be `main_sha`, then `git merge --ff-only <commit>` there.
   - Otherwise: `git update-ref refs/heads/main <commit> <main_sha>`, which fails if `main` moved.
   - If `main` moved, the worktree goes back to its branch and integration starts over at step 1. After 3 tries the run is blocked: `main kept moving during integration`.
   - **Journal: `advanced`.**
6. **Tag** `ticket/T04`, lightweight; with `git.remote` it is [pushed](github.md#tags). A ticket whose tag is there, but whose commit isn't in `main` any more, [doesn't start](run-loop.md#before-a-ticket-starts). **Journal: `tagged`.**
7. **Finish:** the ticket and the run are `done`, the worktree and its branch are torn down, the event `integrate` records `{"commit", "tag"}`, plus the coverage of the landed `gates.json` (the rerun's, or the approved attempt's) and the new [high-water mark](gates.md#coverage) when that moves it, and the run prints `T04 · integrate · merged 3f2a9c1 · ticket/T04`. **Journal: `done`.**

Each journal state is committed to `state.db` in its own transaction before the next step starts.

### Why main is only fast-forwarded

All history work (the merge, conflict resolution, the squash) happens in the run's worktree, which SpoolHQ owns. The user's main checkout only ever sees `merge --ff-only`, `update-ref` and `git tag`. SpoolHQ never rebases, resets, stashes, checks out or cleans there. A conflict, a crash or a failed check can leave the worktree in a mid-merge state, but never `main`.

Merging main into the branch replaces the plan's "rebase onto main". The result is squashed into one commit anyway, so a merge and a rebase give the same tree, and only the merge leaves a conflict in the worktree rather than in the middle of a rewritten history.

### The commit

```text
T04: Project workspace and settings

Added the project workspace and project.yaml validation, with errors
for every bad field.

SpoolHQ-Ticket: T04
SpoolHQ-Run: 12
```

- **Subject:** `T04: <title>`, at most 72 characters. The title is untrusted, so whitespace and control characters (newlines, tabs, escape sequences) become single spaces before it is cut.
- **Body:** the progress entry of the implementer's run note, wrapped at 72 characters.
- **Trailers:** `SpoolHQ-Ticket` and `SpoolHQ-Run`.
- The message is passed as one argument. Author and committer come from the user's git config, with `user.useConfigOnly=true`; hooks and signing are disabled as for every SpoolHQ git call ([git](git.md#hooks-and-signing)).

A ticket the [block resolver](run-loop.md#the-block-resolver) edited lands as more than one commit: each resolution again by itself (`land_resolutions`), then the squash of the agent's work on top.

## Notes files

SpoolHQ is the only writer of its notes files, and never edits, moves or splits a notes file it didn't create. They live in one of two homes, always all together:

| Home | Progress | Full notes | Decisions index | Decision entries |
| --- | --- | --- | --- | --- |
| root | `PROGRESS.md` | `docs/progress/` | `DECISIONS.md` | `docs/decisions/` |
| own folder | `docs/spoolhq/PROGRESS.md` | `docs/spoolhq/progress/` | `docs/spoolhq/DECISIONS.md` | `docs/spoolhq/decisions/` |

`notes_home` (`services/notes/home.py`) picks it from the files alone; there is no setting. The first match wins:

1. `docs/spoolhq/PROGRESS.md` exists: own folder.
2. The root `PROGRESS.md` has a `spoolhq:recent` marker line, and `DECISIONS.md` is missing or has index lines, or only a heading and intro (no line starting `N. `, `- ` or `* `): root.
3. None of `PROGRESS.md`, `DECISIONS.md`, `docs/progress/` and `docs/decisions/` exists: root.
4. Anything else: own folder. That includes a project still in the old flat layout; its old files stay as they are.

A name in another case (`progress.md`) counts as existing, because it is the same file on macOS and Windows, and a symlink is the repo's own file. The merge decides from the main commit it integrates onto, the guard and the prompts from the worktree's base commit, so a ticket's branch can't change its home. The names below are the root ones; in the own folder everything is the same under `docs/spoolhq/`, numbering starts at 001, and index lines name the full path: `012 · Routes are plural · docs/spoolhq/decisions/api.md`.

The implementer hands its full note, summary and decisions back in its [run note](context.md#the-run-note); the squash commit writes them, under the project's run lock, after the merge policy decided (so they don't count toward the diff size). Everything outside what SpoolHQ adds keeps its bytes, and files are read and written as bytes, so line endings and undecodable bytes survive. `CLAUDE.md` is never written. The code is `services/notes/` (`write_notes`, `notes_problems`), which imports no other service.

**The full note** (the run note's `progress`) goes to `docs/progress/T<NN>.md`, `# T07 · Parse slugs (2026-11-20)` then the text; the folder is created when missing. The ticket id is checked (`T` and 2 or 3 digits) before it becomes a path.

**PROGRESS.md.** The newest entries, each the run note's summary of at most 80 words, sit between two marker lines, newest first:

```markdown
<!-- spoolhq:recent:start -->

### T07 · Parse slugs (2026-11-20)

Added slug parsing.

### T06 · … (2026-11-19)

…

<!-- spoolhq:recent:end -->
```

The new entry goes at the top. The newest 5 stay; a sixth deletes the oldest, whose full note is already in its own file. Nothing is archived: `docs/progress-archive.md`, which projects from before T64 may have, is never read or written. Text inside the markers before the first `### ` entry is kept. A missing file is created with a `# Progress` heading and the markers. A file with only one marker, two of either, or the end before the start blocks the ticket ("The notes files don't match: PROGRESS.md needs exactly one spoolhq:recent start and end marker"). Code never rewrites anything outside the markers.

**Decisions** (the split layout): each decision is appended to `docs/decisions/<area>.md` (created with `# Decisions · <area>`) in the format the [context pack](context.md#a-split-decisionsmd) reads, and its index line to `DECISIONS.md`:

```markdown
012. Routes are plural
    Like the rest of the API.

012 · Routes are plural · docs/decisions/api.md
```

`NNN` is one more than the highest number in the index, three digits. Without decisions, an existing `DECISIONS.md` isn't touched; a missing one is created with a `# Decisions` heading.

**The notes check.** Before the commit, `notes_problems` checks `PROGRESS.md`, then compares the index with the area files. Between the markers there are at most 5 entries ("PROGRESS.md has 6 entries, at most 5; the oldest is '### T01 · …'"), each at most 80 words below its heading ("PROGRESS.md: '### T02 · …' has 81 words, at most 80"), and each heading names a ticket whose full note exists ("PROGRESS.md: '### T02 · …' has no docs/progress/T02.md"), which is what makes deleting the oldest safe. A file without markers has no entries; an archive file is ignored. Projects on the old recent-plus-archive layout are not converted and fail this check until recreated (decision 513). For decisions: every index line has exactly one entry in `docs/decisions/*.md` and the reverse, numbers run 1..N without gaps or duplicates, each line names the file its entry is in, and each title is its entry's heading (`N. title`, or the bold part of `N. **title** …`). A `DECISIONS.md` without index lines passes. The first problem blocks the ticket: "The notes files don't match: DECISIONS.md: 2 is missing". A notes file that resolves outside the repository (a symlink) is refused the same way; under `docs/spoolhq` any symlink is, even one that stays inside. Only the home's files are checked: with the own folder, the repo's root `PROGRESS.md`, `DECISIONS.md`, `docs/progress/` and `docs/decisions/` are never judged.

**Agents can't edit them.** `docs/spoolhq/` is off limits in both homes, and the root files (with an old `docs/progress-archive.md`) while they are SpoolHQ's. With the own folder, the repo's own root notes are ordinary files a ticket may change. After each attempt's commit, a branch that adds, changes, deletes or renames a notes file fails the `policy` step with "The agent edited notes files: <file>; put progress and decisions in the run note instead". Unlike [planted agent settings](agents.md#repo-safety), this is not a security issue, so it goes back to the agent as a gate retry. The diff runs from the merge base with the newest commit on the branch that no attempt made (SpoolHQ's squash on a pull request branch, a merge of main), or the branch's base: main or SpoolHQ changing the notes meanwhile never counts.

### A replaced decision

When the approved review says that the ticket [replaces a decision](review.md#product-problems), the same commit marks it (T126, `notes/supersede.py`): ` (superseded by T14)` after the title, in the entry and in the index line alike, and `Superseded by T14: <the ticket's title>` as an indented line under the entry. Every other byte stays, and a decision that is already marked is left alone. The entry stays readable for agents; their prompts say that it no longer applies.

```
012. Routes are plural (superseded by T14)
    Like the rest of the API.
    Superseded by T14: One route per resource
```

## Conflicts

When the merge in step 3 conflicts, the worktree is left mid-merge with its conflict markers, and the run starts an implementer attempt of kind `conflict_retry`. Its prompt lists the conflicting files ("Files with conflicts") and, under "Note from SpoolHQ", says to resolve every marker and keep the intent of both sides.

After that attempt, SpoolHQ stages everything and checks two things: `git ls-files -u` is empty, and no conflicting file has a line that is a conflict marker (a line `=======`, or one starting `<<<<<<<` or `>>>>>>>` followed by a space or nothing else). It then concludes the merge, and the run continues at the gates and then the reviewer. Review retries count as usual.

A conflict in `.spoolhq/` can't come from a ticket. If git reports one, SpoolHQ takes main's side for that folder, and only the other files count as conflicts.

The run is blocked with `merge conflict with main in: <files>` if:

- markers are left behind or files are still unmerged, or
- a second conflict happens in the same run (main moved again and conflicts again).

T42's agent-settings check runs again after the conflict retry's commit, before the gates. It compares against the main that was merged in (the conflict sets the worktree's base to it), so settings main changed don't count as the agent's, while settings the agent writes while resolving block the ticket with "The agent changed agent settings: <files>". A settings change that reaches main during the retry is merged in at integration, as main's own.

## The diff guard

Before the squash commit, every file in `git diff --cached --name-only <main_sha>` is checked. Names are matched case-insensitively.

- **Build junk is left out** of the commit and listed in the run log, as a `log` event with the files and a phase line. The files stay on disk in the worktree; nothing in the main checkout is deleted. Junk is any path through a folder named `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `node_modules/`, `*.egg-info/`, `.pnpm-store/`, `.npm/` or `graphify-out/` (a Graphify graph; SpoolHQ keeps its own outside the repository, see [code graph](codegraph.md)), or through `.yarn/cache/`, and any file named `*.pyc` or `.DS_Store`. A junk path the default branch already tracks (a project that commits its own `graphify-out/`, say) is not junk: its change is committed, and an info `log` event (`tracked files in build folders kept in the commit`) names it.
- **A change to the plan blocks the ticket**: any path in [`.spoolhq/`](run-loop.md#the-plan-in-the-repository), in any spelling. The message is `refusing to merge a change to the plan: <files>`. It is the last line: a ticket's worktree normally [doesn't have the folder](git.md#a-worktree-without-the-plan), and what is written there is removed. It catches another spelling (`.SpoolHQ/`), and in a worktree that shows the plan whatever came after the agent: a format or lock command, the resolver, a solved conflict. If `main` moved since the try started, the files may be main's own, and the integration starts over instead. An open pull request that gets another attempt is checked the same way before the push. What a person changes on GitHub isn't checked.
- **Likely secrets block the ticket**, for a person to look at; nothing is retried. These are `.env` and `.env.*` (but not `.env.example`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `.netrc`, `.npmrc`, `.pypirc`, `credentials.json`, `*.keystore`, and anything under `.ssh/` or `.claude/`. The message is `refusing to commit likely secrets: <files>`.
- **A symlink that points outside the repo blocks**: any added or changed symlink whose target is absolute or, resolved from the link's folder, leaves the repository. The message is `refusing to commit a symlink that points outside the repo: <path> -> <target>`. Symlinks within the repo are allowed. Modes and targets are read from the index, so this works where git checks symlinks out as plain files (Windows). Junk is dropped first, so a link inside `.pnpm-store/` is simply left out.
- **Any added or changed file over 5 MB blocks** (MB = 1,048,576 bytes): `file too large to commit: <file> (12.3 MB)`.

A block here puts the worktree back on its branch, so the work can be inspected as it was.

## A dirty main checkout

**A dirty main checkout never blocks the ticket; integration waits.** If `main` is checked out and has uncommitted changes or untracked files, the ticket and the run stay in `awaiting_approval` with:

```text
main checkout has uncommitted changes in /home/u/code/x; commit or stash them, then approve the ticket or run spool run integrate demo T04:
   M src/app.py
```

SpoolHQ touches nothing there. Once the checkout is clean, `spool run integrate demo T04` merges. A rebase or merge in progress in the main checkout waits the same way. If `main` isn't checked out (another branch is), the checkout's state doesn't matter, because `update-ref` never touches the working copy.

## Crash recovery

At daemon startup, after the run log marks the stopped daemon's runs `interrupted` and before worktree recovery ([git](git.md#crash-recovery)), every open journal row (`merging`, `committed`, `pushed`, `advanced` or `tagged`) is checked (a project with `git.remote` asks the remote first: [GitHub delivery](github.md#crash-recovery)):

| Found | Recovery |
| --- | --- |
| `main` is at (or past) the squash commit | The advance happened. Finish: tag, ticket and run `done`, event `integrate`, journal `done`, worktree and branch removed. |
| `main` hasn't reached it, and the main checkout is clean (or `main` isn't checked out) | The worktree goes back to its branch (`git merge --abort` if needed). Ticket and run go to `awaiting_approval`: `integration interrupted; run spool run integrate <project> <ticket>`. |
| `main` hasn't reached it, and the main checkout is dirty (a fast-forward cut off mid-checkout looks like this) | The checkout is not touched. Ticket and run go to `awaiting_approval`: `integration interrupted while updating <repo>; check git status there before retrying`. |
| A rebase or merge is in progress in the main checkout | Nothing is done. The row is reported and stays open for the next startup. |

Every step is safe to repeat, and a recovered row is closed, so running recovery twice changes nothing. A row whose integration stopped before `main` moved (a conflict, failing gates, a block or a wait) is closed as `abandoned` when it stops, so recovery never sees it.

### The journal (schema version 3; T17 adds two states)

```sql
CREATE TABLE integrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    ticket_id TEXT NOT NULL,
    default_branch TEXT NOT NULL,
    main_sha TEXT NOT NULL,          -- main when the integration started
    commit_sha TEXT,                 -- the squash commit, from `committed` on
    state TEXT NOT NULL,             -- merging | committed | pushed | advanced | tagged | done | abandoned | pr_open
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

`pushed` (T17) means the remote has the commit; `pr_open` closes a row delivered as a pull request until it is merged (`done`) or closed (`abandoned`). `start_integration`, `set_integration_state`, `get_integration` and `open_integrations` are in `services/runs/journal.py`.

## `spool run approve` (`spool run integrate`)

```sh
spool run approve <project> <ticket>     # spool run integrate is an alias
```

This integrates a ticket that waits in `awaiting_approval` with its worktree: one the [merge policy](merge-policy.md#local-approval) held for you (hold mode included), or one held by a dirty checkout or an interrupted integration. It calls `POST /api/projects/{name}/tickets/{id}/approve`, which continues the ticket's run in the daemon, then follows it like `spool run next`. Any other ticket is refused: `T04 is ready, not awaiting approval`. `spool run reject <project> <ticket> --note "..."` sends it back to the implementer instead.

## Hold mode

```yaml
run:
  integration: hold     # default: local
```

With `hold`, an approved ticket is not merged: the merge policy's `hold_mode` rule holds it, with any other rule that holds, and it waits in `awaiting_approval` with its worktree kept:

```text
T04 needs you: hold_mode (run.integration is hold); approve with `spool run approve demo T04` or reject with `spool run reject demo T04 --note "..."` — worktree kept at /home/u/.spoolhq/worktrees/demo/T04
```

`spool run all` stops there. It is for users who want to look at each change before it lands on `main`.
