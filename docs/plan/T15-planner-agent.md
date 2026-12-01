### T15 · Planner agent

From a spec to a ticket plan you approve. *Depends on: T06, T09 · 3.5 h*

- Reads `CONTEXT.md` and the chosen template's description; writes draft tickets with scope, dependencies, estimate, "Done when" and `review_required`.
- Output is JSON checked against the ticket schema and the graph rules from T06, then written as draft files.
- Nothing runs until `orch plan approve`. Re-planning keeps tickets the user has edited.
- Planning rules (ticket size, one branch per ticket, tests in every ticket) live in an editable prompt file.

Done when:

- [ ] Given the dashboard spec, the plan validates with no cycles and every ticket has a "Done when"
- [ ] A ticket the user edited survives a re-plan unchanged

## Progress

## T15 · Planner agent

- `services/planner/` (new): the `<plan>` schema and title cleaning (`model.py`), parsing and checks against the kept tickets and T06's graph validation (`validate.py`), the sandboxed prompt (`prompt.py`, template `services/context/prompts/planner.md.j2`), draft files, `plan.json` hashes, the re-plan split, all-or-nothing writes and `approve_plan` (`store.py`), and `generate_plan` with one retry and the token budget (`planner.py`).
- Run log: `runs.kind` (`ticket` | `plan`, schema 5), `start_plan_run`, attempt kind `plan` in `runs/plan/`; resume skips plan runs. `services/runloop/planning.py`: `PlanJobs` runs the planner on a daemon thread; `Agents.planner`.
- CLI: `spool plan generate|show|approve`. API: `POST /api/projects/{name}/plan` (202) and `/plan/approve`; `RunView.kind`.
- `slugify` moved to `core/ids.py`. Fixtures: the dashboard spec and a recorded 18-ticket plan run (`tests/fixtures/planner/`), the golden planner prompt.
- Docs: new `docs/planner.md`; `ticket-format.md`, `agents.md`, `project-yaml.md`, `runs.md`, `architecture.md`, `context.md`, `scheduler.md`, `testing.md`, the docs index and the README; DECISIONS 206–220.
- Real run (a three-paragraph spec for a small CLI tool): 1 call, 19,138 in (15,506 cache reads) and 3,414 out, 8,596 weighted; six tickets, valid.
