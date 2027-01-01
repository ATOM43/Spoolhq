# Merge policy

After a review ends `approved` (or `needs_human`: the reviewer's answer could not be read), the merge policy decides whether the work can land by itself or needs a person. It can only add human checks: no setting lets a `needs_human` verdict or a [diff-guard](integration.md#the-diff-guard) refusal go straight to main.

The code is in three parts. The policy itself is `services/runloop/policy.py`: plain values in, a `PolicyDecision` out, no git and no I/O. Its input, the files the squash diff changes with their line counts, comes from `services/git/diffstat.py` (`git diff --cached --numstat -z --find-renames`). The wiring is `services/runloop/approval.py` (the decision during integration, `approve` and `reject`), called from T14's `LocalIntegrator` and T17's `Delivery`.

## When it runs

During [integration](integration.md#the-steps), after main has been merged into the worktree (and the gates rerun if that brought anything), after the squash is staged and the diff guard has passed, and before the commit: the policy sees exactly what would land. SpoolHQ's own `PROGRESS.md` entry, added right after, isn't part of it. A run whose gates failed never gets here (the reviewer only runs after passing gates), and neither does one whose retries ran out, whose agent failed or whose diff the guard refused: those block as before.

## The rules

Every rule is evaluated, and every one that holds is recorded, not just the first.

| Rule | Holds when | Detail |
| --- | --- | --- |
| `needs_human` | the reviewer's answer could not be read twice, so the work has no review (listed first) | the errors, first 200 characters |
| `review_required` | the ticket has `review_required: true` (set by the planner or you) | `the ticket is marked review_required` |
| `diff_size` | added plus removed lines exceed `merge_policy.max_diff_lines` (default 400). Lockfiles (`uv.lock`, `poetry.lock`, `pnpm-lock.yaml`, `package-lock.json`, `yarn.lock`, `Cargo.lock`, in any folder) don't count; binary files count as 0 lines | `812 lines > 400` |
| `protected_paths` | any changed, added, deleted or renamed path (the old or the new name) matches a protected pattern | the matching paths, at most 10, then `and N more` |
| `new_dependencies` | the diff adds a dependency name to a manifest, and `merge_policy.new_dependencies` is `approve` (the default) | the names, at most 10, then `and N more`; the drawer's chip reads `Adds dependencies: httpx, left-pad`. Since T97 the same setting is applied earlier, before SpoolHQ resolves anything ([run loop](run-loop.md#dependencies)), and names approved there aren't asked about again here |
| `unanchored_criteria` | only with `run.unattended: true`: the ticket carries the planner's `unanchored_criteria` flag | `no gate checks its criteria beyond smoke` |
| `resolver_touched` | the [block resolver](run-loop.md#the-block-resolver) ever changed the ticket's criteria or gave its implementer a note, in any of its runs | `SpoolHQ's resolver changed item 3` |
| `unverified_items` | the review could not verify some items and [unattended mode let the ticket go on](run-loop.md#unverified-items) | `unverified items: 2` |
| `hold_mode` | `run.integration: hold` | `run.integration is hold` |

In [unattended mode](run-loop.md#unattended-mode) `review_required` and `diff_size` are waived, and the others only when `run.unattended_allow` names them; `hold_mode` is never waived. Allowing `resolver_touched` waives that one rule: every other rule still holds the ticket, and it got here only because its gates and its review passed, with [the reviewer judging every item the resolver changed](review.md#items-the-gates-checked). With `run.unattended` off the list is ignored, so a resolver-touched ticket always waits. `unverified_items` works at two points: the run loop blocks such a ticket after its review unless the rule is allowed, and here it is recorded as waived, with the item numbers. If the permission was taken back in between, the ticket waits for you.

**Don't squash a pull request that holds a resolver commit.** Use a merge commit or rebase: "Squash and merge" folds the resolver's change into the agent's work, and it can no longer be reverted on its own. Such a pull request says so at its top; nothing detects or stops a squash.

No rule holds: the ticket goes **direct** (local fast-forward, or a push to GitHub).

### New dependencies

The manifests are compared between main and the staged squash (`services/runloop/dependencies.py`), parsed with the standard library: `pyproject.toml` (`project.dependencies`, `project.optional-dependencies`, `dependency-groups`; names normalised like pip, so `SQLAlchemy` is `sqlalchemy`), `package.json` (`dependencies`, `devDependencies`), `Cargo.toml` (`[dependencies]`, `[dev-dependencies]`, `[build-dependencies]`, `[workspace.dependencies]`) and `requirements*.txt` (option lines such as `-r` and `-e`, and URLs, are skipped), in any folder. A name present after but not before, per manifest, counts. A dependency on [another part of the same repository](run-loop.md#a-dependency-inside-the-repository) doesn't; one that was local and now comes from outside does. Version changes, removals and lockfile-only changes don't; a manifest that doesn't parse has no names. With a remote the ticket opens a pull request, without one it waits for your approval, like the other rules. Manifests are also [protected paths](#protected-paths) by default, so that rule fires too unless you change the list; this one names what was added.

### Protected paths

The default list:

- CI and tooling: `.github/**`, `justfile`, `Makefile`, `**/Dockerfile`, `docker-compose*.yml`
- migrations: `**/migrations/**`, `**/alembic/**`
- auth and security: `**/auth/**`, `**/*auth*.py`, `**/security/**`
- dependencies: `**/pyproject.toml`, `**/package.json`, `**/Cargo.toml` and each lockfile above as `**/<name>`
- agent instructions: `CLAUDE.md`, `**/CLAUDE.md`, `.claude/**`, `prompts/**`

Patterns match repo-relative POSIX paths, case-sensitively, the same on every OS. `*` and `?` stay within one folder; `**` matches any number of folders, including none. So `**/migrations/**` matches `migrations/0001.py` and `a/b/migrations/c/d.py` but not `migrationsx/a.py`, `justfile` matches only at the root, and `**/CLAUDE.md` matches `CLAUDE.md` and `backend/CLAUDE.md`.

### The setup ticket

The ticket that sets up a [new stack](run-loop.md#the-setup-ticket) always writes a justfile, manifests and lockfiles, and the user approved it with the plan. So `protected_paths` doesn't count for those files when main doesn't have them yet. It is recorded in `waived` with `by: plan`, attended or not. A path that another protected pattern matches too (`.github/**`, `**/auth/**`) still counts, and so does every match of `protected_paths_extra`. `new_dependencies` lists only what neither the plan nor a person approved.

In [existing code](planner.md#existing-code-without-a-test-command) the files may be on main already: a changed justfile, manifest or lockfile doesn't count either, unless a manifest holds a package or a package setting that neither the plan nor a person approved.

The justfile's commands are then read by the reviewer only. To see them yourself, put `justfile` into `protected_paths_extra` before you run the ticket.

## Changing it

In `project.yaml` ([reference](project-yaml.md)):

```yaml
merge_policy:
  max_diff_lines: 800                 # 10 to 100,000
  protected_paths_extra: ["infra/**"] # added to the default list
  # protected_paths: ["docs/**"]      # replaces the default list
```

A pattern that is absolute (`/etc/x`, `C:/x`), contains a `..` folder or is empty is refused with the field's name: `project.yaml: merge_policy.protected_paths[0]: must be a repo-relative pattern, got '/etc/x'`.

## What happens

| | With `git.remote` | Without |
| --- | --- | --- |
| no rule holds | pushed to the default branch ([direct mode](github.md#direct-mode-push-before-advancing)) | merged into local main ([integration](integration.md)) |
| a rule holds | a pull request ([PR mode](github.md#pr-mode)) whose body starts with a **Why this needs you** section listing every rule hit | local approval (below) |
| `hold_mode` holds | local approval, as before T18 | local approval |

### Local approval

The squash is undone (the worktree goes back to its branch, nothing is committed), the ticket and the run go to `awaiting_approval` with the worktree kept, and the reason lists the hits:

```text
T04 needs you: diff_size (812 lines > 400), protected_paths (.github/workflows/ci.yml); approve with `spool run approve demo T04` or reject with `spool run reject demo T04 --note "..."` — worktree kept at /home/u/.spoolhq/worktrees/demo/T04
```

```sh
spool run approve <project> <ticket>                 # integrate it (spool run integrate is an alias)
spool run reject <project> <ticket> --note "<text>"  # send it back with your note
```

**Approve** integrates the ticket through the usual path (merge main in, gates if main moved, squash, deliver). The approval is recorded for that attempt (a `log` event with `approved_attempt`), so the policy, run again, lets it through: without a remote it goes direct; with a remote (hold mode), `hold_mode` no longer applies, and any other rule that still holds opens a pull request. The decision is logged with `"approved_by_user": true`. A ticket waiting for another reason (a dirty main checkout, an interrupted integration) is integrated with the policy applied as usual.

**Reject** starts a new attempt of kind `pr_changes` in the kept worktree, with your note in the implementer's prompt under "Note from the user", then gates, reviewer and policy again. A reject without `--note` is refused: `say what should change with --note`.

The API has the same two: `POST /api/projects/{name}/tickets/{id}/approve` (`/integrate` is an alias) and `POST /api/projects/{name}/tickets/{id}/reject` with `{"note": "..."}`. Both return the run; a ticket that isn't waiting gives 409 `T04 is ready, not awaiting approval`.

## The record

Every decision, direct or not, is an event `policy.decision` in the run log, `{"mode": "direct" | "pr" | "approval", "rules": [{"rule", "detail"}, …]}`, and is stored on the run row's `policy` column ([run log](runs.md), schema 7). It shows in:

- `spool run status`: `needs you: diff_size (812 lines > 400), protected_paths (.github/workflows/ci.yml)`
- `spool runs show <project> <run>`: `policy: approval · needs you: …`, or `policy: direct · no rule holds`
- the API's run response: `policy` with `mode`, `rules` and that `summary` line.
