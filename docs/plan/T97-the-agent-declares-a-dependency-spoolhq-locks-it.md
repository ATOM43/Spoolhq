### T97 · The agent declares a dependency, SpoolHQ locks it

A ticket that needs a new dependency can be done: the agent edits the manifest only, and SpoolHQ approves, locks and commits the lockfile outside the sandbox; a hand-edited lockfile is refused. *Depends on: T71 · 4 h*

- A lockfile guard: after implement, an attempt whose diff touches `pnpm-lock.yaml`, `package-lock.json`, `yarn.lock`, `uv.lock`, `poetry.lock`, `Cargo.lock` or `go.sum` is rejected before the gates as its own failure class, `lockfile_edited`, saying SpoolHQ generates lockfiles and the agent changes only the manifest; it enters the no-progress fingerprint. The lockfile names live in one place with the manifest names beside them.
- An optional `lock` command in the template contract that resolves the manifests and rewrites the lockfiles, the only thing allowed to; `fastapi-react` declares one recipe covering `pnpm --dir frontend install --lockfile-only` and `uv lock --directory backend`; documented in `docs/templates.md`.
- When an attempt changes a manifest, before the install gate: compute the dependencies added, removed or changed; apply the `new_dependencies` policy (decision 429) **before** the lock command runs (unattended: `run.unattended_allow`, documented as resolving agent-picked packages without a person); run the declared `lock` outside the sandbox through the exact-match command path; commit the lockfiles as a separate SpoolHQ-attributed commit; then the gates, with the install stamp recomputed (decision 495). No `lock` declared: refuse, naming the command to declare; no install fallback.
- Recovery: when install fails and a lockfile on the branch differs from main's, restore it from main, regenerate it with `lock` if a manifest also changed, and retry once; only then block, saying what was restored.
- The implementer prompt says how to add a dependency (manifest, exact pinned version), never to touch a lockfile, and that SpoolHQ locks and commits; the blanket "don't install or download anything" wording goes.
- The Run tab and `spool` show a `lockfile_edited` rejection with its reason, the dependency list awaiting approval, and SpoolHQ's lock commit apart from the agent's, with icon and label.
- Out of scope: the Codex denial misclassification and the retry prompt's "they will stay denied" line, the sandbox's network policy, the gate order, T96's data directory, T92's matcher, T93's `select`, any new package manager.

Done when:

- [x] An agent edit to any lockfile is rejected as `lockfile_edited` before the gates, with a message saying SpoolHQ generates them
- [x] `lock` is in the template contract and `fastapi-react` declares one covering both sides
- [x] A manifest change triggers approval, then the `lock` command outside the sandbox, then a separate SpoolHQ-attributed lock commit, then the gates
- [x] Approval is requested before anything is resolved — asserted on ordering
- [x] A manifest change with no `lock` command refuses and names what to declare
- [x] A dependency without an exact pinned version is rejected
- [x] A broken lockfile is restored from main and retried once instead of blocking, with T12's integrity case asserted by name
- [x] The implementer prompt tells the agent how to add a dependency and never to touch a lockfile
- [x] Plan.md, the T97 file and the totals are updated
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

The agent edits manifests only; SpoolHQ approves, locks and commits (`services/runloop/locking.py`, docs/run-loop.md#dependencies). After implement and commit: a guard refuses an attempt whose own commits (first parent, combined diff for merges) touch a lockfile as `lockfile_edited`, putting the lockfiles back in a SpoolHQ commit; also on the early-stop path. Then the manifest diff (added, removed, changed, from `dependencies.dependency_changes`); each added or changed dependency must be pinned exactly or it goes back as `policy_denied` (`unpinned <name>`); no `commands.lock` blocks naming it; `new_dependencies` is applied before the lock runs (`approve`: the run is held, the attempt `interrupted`; `spool run approve` starts a new `lock` attempt kind with no agent; `reject` restores the manifests and the agent gets the note; `allow` or `run.unattended_allow` lock at once, recorded); `commands.lock` runs through `exact_command` + `try_command` outside the sandbox and may write only lockfiles; the lockfiles are committed with author `SpoolHQ <spoolhq@localhost>`; then the gates, the install stamp following the new lockfile. A failing install with lockfiles differing from main restores them from main, locks again if the manifests differ, and retries once before blocking with what was restored. The merge policy no longer asks again about names approved before locking. `lock` is in `project.yaml`, the template contract and creation; `fastapi-react` declares `just lock` (`uv lock --directory backend`, `pnpm --dir frontend install --lockfile-only`). The implementer prompt and template CLAUDE.md say how to add a dependency and never to touch a lockfile. Attempts carry a `lock` record (migration 15), shown in the API with a summary, in `spool runs show` (Dependencies section, `+lock`), and in the Run tab's attempt badge. Decisions 671–677.

Verified for real: T12's branch (`68d4011`, a copy of its repo) now fails pnpm with the same `ERR_PNPM_MISSING_TARBALL_INTEGRITY`, gets `frontend/pnpm-lock.yaml` restored from main, is held for `@tanstack/react-query 5.66.0` and `react-router-dom 6.30.3`, and after approval is locked by `just lock`, installs and merges. Lint and tests pass (daemon coverage 96.9%); frontend and Tauri app build locally.

Left open: `go.sum` is refused but Go dependencies can't be added (no Go manifest support); a failing lock command can't tell a registry outage from a bad version, so an outage costs two attempts before the no-progress stop; uv and pnpm also reject a lockfile for non-dependency manifest changes (`requires-python`, pnpm overrides), which don't trigger a lock.
