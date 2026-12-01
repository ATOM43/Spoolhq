### T36 · New project dialog

Create a project from the app with a visible checklist. *Depends on: T35 · 2 h*

- Source switch **Template / Existing repo / Empty repo**; template cards.
- Name with slug check and workspace preview; repo folder picker; stack commands pre-filled.
- A collapsed **More** section: GitHub remote, merge preset, ClickUp list.
- A live create checklist with **Fix** and **Cancel** on failure.
- The old two-step flow removed.

Done when:

- [ ] A project can be created from each of the three sources without the CLI
- [ ] A failed step shows its error and output and returns to the field that caused it

## Progress

## T36 · New project dialog

- Daemon: `GET /api/templates` adds `commands` (`install`, `lint`, `test` from the contract); a job's `commands` step adds `passed`. While a running job holds a project, the list and detail answer `run_state: "creating"` with `job_id` and read nothing else (no `project.yaml` validation, no run log). TS client regenerated.
- CLI: `spool init --template` takes a built-in name, a local folder or a git URL again, plus `--template-ref` and `--branch` (template or empty repo, default `main`; refused for an existing repo with "An existing repo uses its checked-out branch"), through a CLI-only `Local` option on `check_request`; `CreateProject` is unchanged and the API still refuses a folder or URL. Folder and URL templates pass `check_safe`; step 2 renders the commit step 1 resolved; `template.name` is the contract's name.
- Desktop: `features/project-create` rewritten to D1 (560 px, ✕): source switch, template cards with Bundled badge, name with live slug check, workspace path, repo folder with picker and per-source help, stack commands (pre-filled / "e.g. just test" / optional), "More" (remote, merge preset, ClickUp list); Create posts, 422 errors at their field; checklist polled every 500 ms (stops on close) with icon + label per step and "n of 3 passed"; failure shows message, output and rollback, **Fix** focuses the failed field; Cancel and close ask first, then cancel; success opens the panel on Spec with the toast "Project created — write your spec next" (new shared `showToast`/`Toaster`). Home shows "Creating…" and no Needs-you card or event stream for such a project. The two-step dialog and its placeholder commands are gone.
- Tests: daemon (template commands, `creating` not validated, gone after rollback, `passed`, CLI folder/git-URL/unsafe templates, `--branch dev`, `--branch` with an existing repo, bad branch, API 422 for folder/URL and unknown `template_ref`/`branch`), Vitest (fields and help per source, `VW`, pre-filled commands, empty repo without commands, 422 at its field, step states, failure output and Fix focus, left-behind line, Cancel confirm, success navigation and toast, polling stops on close, templates Retry, Home "Creating…").
- Docs: `api.md` (template `commands`, `passed`, a project being created), `templates.md`, README (`spool init` options); DECISIONS 345–349.

## Chore · T36 follow-ups

- Daemon: an ended creation job whose rollback left paths is listed by `GET /api/projects` as `run_state: "cleanup_failed"` with `job_id` and `left` (kept 1 h); `POST /api/jobs/{id}/dismiss` forgets it. TS client regenerated.
- Desktop: Home shows such a project only as a Needs-you card "Couldn't clean up <name>" with the paths and **Dismiss**; a Cancel whose rollback leaves something shows an error toast. The panel of a project being created shows "Creating…" and the job's live checklist, nothing else; it opens on Spec on success and says "This project wasn't created" with **Back to Home** on failure or cancel.
- A real failing `test` command (a script printing `FAILED test_example`, exit 1) shows its own output in the failed step for every source; no fix was needed.
- Tests: daemon (left paths listed and dismissed, clean rollback not listed, running job not dismissed, a read-only repo the rollback can't delete, the real failing command per source), Vitest (Needs-you card and Dismiss, cancel toast, panel creating / success on Spec / failure).
- Docs: `api.md` (rollback left behind, dismiss, the panel while creating); DECISIONS 350–351.
