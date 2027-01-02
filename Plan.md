# Agent Orchestrator — Ticket Plan

Oct 17, 2026 · @Atom

## Overview

The app turns a written task spec into an approved ticket plan, then has one coding agent implement the tickets in dependency order. Each ticket reaches main only after tests and an independent review pass. v1 is **173 tickets in 6 phases, about 474 hours** for one developer.

**What v1 includes**

- Projects as folders, like Claude Projects: the spec (`CONTEXT.md`), settings (`project.yaml`), tickets as markdown files, and a log of every agent run.
- A planner agent that splits the spec into tickets. You approve the plan before anything runs.
- Reusable stack templates (Copier), so every generated project starts with the same layout and the same `install`, `test` and `lint` commands.
- One agent at a time, running directly on your machine in a git worktree.
- Local git first. With GitHub configured, simple tickets merge into main and push; review-required tickets open a pull request and wait for you.
- One-way sync of tickets to ClickUp.

**Not in v1** (see Later phases): Docker isolation, parallel agents, Jira, two-way tracker sync.

**The parts**

- **Daemon** (Python, FastAPI): owns projects, the run loop, git and the tracker. Keeps running when the window closes, and runs headless on a server.
- **CLI** (`orch`, Typer): every action without the UI. It is how the tool builds itself from Phase 3 on.
- **Desktop app** (Tauri 2, React, TypeScript): a view and control panel over the daemon's API.
- **Agent runtime**: an `AgentRunner` interface, with adapters for the coding CLIs people already pay for (Claude Code by default, Codex), so a subscription is enough; the Claude Agent SDK covers API keys.

**How the tickets are sliced** (same rules as the dashboard plan)

- Loop before UI: the run loop is the product, the app is a window onto it.
- One ticket = one branch = one pull request, merged before the next starts.
- Each ticket is 1.5 to 4 hours and ends with a "Done when" checklist.

**Build it with itself.** After T14 the tool can take one ticket from ready to merged. From T15 on, write each ticket as a file and let the orchestrator implement it while you review. Every failure it hits becomes a bug report for the next ticket.

## Prior art

Several open-source tools cover parts of this, and Kontora comes close to the run loop. None combines a spec-to-plan step, reusable stack templates, an autonomous dependency-ordered loop with a merge policy, and ClickUp sync. That combination is the reason to build it.

| Tool | What it does | Missing for this project | Licence |
| --- | --- | --- | --- |
| [Kontora](https://github.com/worksonmyai/kontora) | Markdown tickets run through implement → review → fix → commit pipelines; one worktree per ticket; TUI and web board | Planner from a spec, stack templates, tracker sync | Apache-2.0 |
| [Task Master](https://github.com/eyaltoledano/claude-task-master) | Parses a PRD into tasks with dependencies; CLI and MCP server | Does not run, check or merge anything | MIT + Commons Clause |
| [OpenAI Symphony](https://github.com/openai/symphony) | Polls Linear, runs one agent per issue in its own workspace, opens a PR | Linear only; no planning step | Apache-2.0 |
| [Vibe Kanban](https://github.com/BloopAI/vibe-kanban) | Kanban board; each card runs an agent in its own branch, terminal and dev server | You drive each card; no autonomous loop. Company shut down April 2026, now community-maintained | Apache-2.0 |
| [Claude Squad](https://github.com/smtg-ai/claude-squad) | Terminal manager for several agent sessions in tmux and worktrees | No tickets, plan or merge policy | AGPL-3.0 |

**Worth borrowing**

- Ticket files with YAML frontmatter, as Kontora does, so tickets stay readable and diffable.
- Symphony's agent policy kept in a versioned file inside the repo (`WORKFLOW.md`).
- Vibe Kanban's split between a task and its attempts, which maps onto tickets and runs here.

**Before T01:** spend two hours running Kontora on the dashboard spec. If its pipeline already covers Phase 2, build the planner, templates and tracker on top of it instead; Apache-2.0 allows that. Task Master's Commons Clause forbids competing products built on it, so it is not a base.

## Ticket map

Work top to bottom in ticket order; with one developer the order matters more than the critical path. Milestone M1 (self-hosting) comes after T14, M2 (v0.1.0 release) after T26.

&#91;embedded content: v1 roadmap · 6 phases, 2 milestones\]

The CLI and run loop come first, so from Phase 3 on the orchestrator writes its own code; the UI follows once there is something worth watching.

Each ticket's detail is its own file under `docs/plan/`, linked from its ID; adding a ticket means one new file plus one row here ([format](docs/plan/README.md)).

| ID | Ticket | Phase | Depends on | Est. \[h\] |
| --- | --- | --- | --- | --- |
| [T01](docs/plan/T01-repository-and-tooling.md) | Repository and tooling | 0 Scaffolding | — | 2 |
| [T02](docs/plan/T02-daemon-and-cli-scaffold.md) | Daemon and CLI scaffold | 0 Scaffolding | T01 | 1.5 |
| [T03](docs/plan/T03-desktop-shell.md) | Desktop shell | 0 Scaffolding | T02 | 2.5 |
| [T04](docs/plan/T04-project-workspace-and-settings.md) | Project workspace and settings | 1 Project model | T02 | 2 |
| [T05](docs/plan/T05-ticket-file-format-and-store.md) | Ticket file format and store | 1 Project model | T04 | 2.5 |
| [T06](docs/plan/T06-dependency-graph-and-scheduler.md) | Dependency graph and scheduler | 1 Project model | T05 | 2 |
| [T07](docs/plan/T07-run-log-and-event-bus.md) | Run log and event bus | 1 Project model | T02 | 2 |
| [T08](docs/plan/T08-git-workspace-manager.md) | Git workspace manager | 2 Run loop | T04 | 2.5 |
| [T09](docs/plan/T09-agent-runner-and-claude-code-cli.md) | Agent runner and Claude Code CLI | 2 Run loop | T02 | 3 |
| [T10](docs/plan/T10-context-pack-and-prompts.md) | Context pack and prompts | 2 Run loop | T05, T09 | 2 |
| [T11](docs/plan/T11-quality-gates.md) | Quality gates | 2 Run loop | T04 | 2 |
| [T12](docs/plan/T12-reviewer-agent.md) | Reviewer agent | 2 Run loop | T09, T11 | 2.5 |
| [T13](docs/plan/T13-run-loop.md) | Run loop | 2 Run loop | T06, T07, T08, T10, T11, T12 | 3.5 |
| [T14](docs/plan/T14-local-integration.md) | Local integration | 2 Run loop | T13 | 2.5 |
| [T15](docs/plan/T15-planner-agent.md) | Planner agent | 3 Planner and Git | T06, T09 | 3.5 |
| [T16](docs/plan/T16-template-library.md) | Template library | 3 Planner and Git | T04, T11 | 3.5 |
| [T17](docs/plan/T17-github-delivery.md) | GitHub delivery | 3 Planner and Git | T14 | 3.5 |
| [T18](docs/plan/T18-merge-policy.md) | Merge policy | 3 Planner and Git | T12, T17 | 1.5 |
| [T19](docs/plan/T19-live-api.md) | Live API | 4 Desktop UI | T07, T13 | 2.5 |
| [T20](docs/plan/T20-event-bridge-home-and-new-project.md) | Event bridge, Home and New project | 4 Desktop UI | T03, T19 | 2 |
| [T21](docs/plan/T21-tickets-tab-and-plan-review.md) | Tickets tab and plan review | 4 Desktop UI | T15, T36 | 2.5 |
| [T22](docs/plan/T22-live-run.md) | Live run | 4 Desktop UI | T37 | 2 |
| [T23](docs/plan/T23-bundled-daemon.md) | Bundled daemon | 4 Desktop UI | T21, T40, T36, T37, T41, T42, T43, T44, T45, T46, T47, T48, T51 | 2 |
| [T24](docs/plan/T24-tracker-adapter-and-clickup.md) | Tracker adapter and ClickUp | 5 Release | T05, T14 | 3 |
| [T25](docs/plan/T25-dogfood-benchmark-setup.md) | Dogfood benchmark setup | 5 Release | T16, T18, T21, T40 | 2.5 |
| [T26](docs/plan/T26-documentation-and-release.md) | Documentation and release | 5 Release | T50, T52, T53, T74, T118, T119, T120, T144, T146, T147, T149, T154, T155, T158, T161 | 2.5 |
| [T27](docs/plan/T27-agent-roles-custom-endpoints-and-contract-suite.md) | Agent roles, custom endpoints and contract suite | 3 Planner and Git | T09, T14 | 2 |
| [T30](docs/plan/T30-codex-cli-backend.md) | Codex CLI backend | 3 Planner and Git | T27 | 2 |
| [T31](docs/plan/T31-claude-agent-sdk-backend.md) | Claude Agent SDK backend | 3 Planner and Git | T27 | 2 |
| [T28](docs/plan/T28-code-graph-with-graphify.md) | Code graph with Graphify | 3 Planner and Git | T14, T16 | 2.5 |
| [T32](docs/plan/T32-settings-project-panel-and-spec-tab.md) | Settings, project panel and Spec tab | 4 Desktop UI | T20 | 2 |
| [T33](docs/plan/T33-home-and-project-panel-polish.md) | Home and project panel polish | 4 Desktop UI | T32 | 2 |
| [T34](docs/plan/T34-settings-polish-and-secret-test.md) | Settings polish and secret test | 4 Desktop UI | T33 | 1.5 |
| [T35](docs/plan/T35-project-creation-job.md) | Project creation job | 4 Desktop UI | T34, T16 | 2 |
| [T36](docs/plan/T36-new-project-dialog.md) | New project dialog | 4 Desktop UI | T35 | 2 |
| [T37](docs/plan/T37-ticket-drawer-and-actions.md) | Ticket drawer and actions | 4 Desktop UI | T21 | 2.5 |
| [T38](docs/plan/T38-add-ticket.md) | Add ticket | 4 Desktop UI | T37 | 1.5 |
| [T39](docs/plan/T39-run-details.md) | Run details | 4 Desktop UI | T22 | 2 |
| [T40](docs/plan/T40-past-runs-and-replay.md) | Past runs and replay | 4 Desktop UI | T39 | 2 |
| [T41](docs/plan/T41-draft-tickets-with-the-planner-daemon-and-cli.md) | Draft tickets with the planner (daemon and CLI) | 4 Desktop UI | T38, T15 | 2 |
| [T42](docs/plan/T42-repo-safety.md) | Repo safety | 4 Desktop UI | T36 | 1.5 |
| [T43](docs/plan/T43-existing-repo-onboarding.md) | Existing repo onboarding | 4 Desktop UI | T42 | 2.5 |
| [T44](docs/plan/T44-drafting-in-the-form.md) | Drafting in the form | 4 Desktop UI | T41 | 2 |
| [T45](docs/plan/T45-agent-notes-written-by-code.md) | Agent notes written by code | 3 Planner and Git | T14, T16 | 1.5 |
| [T46](docs/plan/T46-notes-layout-in-templates-and-old-projects.md) | Notes layout in templates and old projects | 3 Planner and Git | T45 | 2 |
| [T47](docs/plan/T47-project-settings-agents.md) | Project settings: agents | 4 Desktop UI | T32, T27 | 2 |
| [T48](docs/plan/T48-quality-gates-for-projects.md) | Quality gates for projects | 3 Planner and Git | T46 | 2 |
| [T49](docs/plan/T49-background-running-and-tray.md) | Background running and tray | 4 Desktop UI | T23 | 1.5 |
| [T50](docs/plan/T50-installers-and-update-feed.md) | Installers and update feed | 4 Desktop UI | T49 | 2.5 |
| [T51](docs/plan/T51-tracker-sync-in-the-app.md) | Tracker sync in the app | 4 Desktop UI | T24, T33 | 1.5 |
| [T52](docs/plan/T52-update-check-in-the-app.md) | Update check in the app | 4 Desktop UI | T50 | 1.5 |
| [T53](docs/plan/T53-dogfood-run.md) | Dogfood run | 5 Release | T25, T104, T105, T106, T111, T124, T135, T148 | 3 |
| [T54](docs/plan/T54-gate-feedback-the-implementer-can-act-on.md) | Gate feedback the implementer can act on | 5 Release | — | 3 |
| [T55](docs/plan/T55-the-implementer-can-run-the-project-s-own-commands.md) | The implementer can run the project's own commands | 5 Release | — | 2.5 |
| [T56](docs/plan/T56-test-guard-honours-a-ticket-s-declared-deletions.md) | test_guard honours a ticket's declared deletions | 5 Release | — | 2.5 |
| [T57](docs/plan/T57-the-drawer-stops-caching-the-not-ready-gates-result.md) | The drawer stops caching the not-ready gates result | 5 Release | — | 2.5 |
| [T58](docs/plan/T58-cap-gate-excerpts-across-all-gates.md) | Cap gate excerpts across all gates | 5 Release | — | 1 |
| [T59](docs/plan/T59-per-gate-floor-honest-cut-counts-and-a-ci-retry.md) | Per-gate floor, honest cut counts, and a CI retry | 5 Release | — | 1.5 |
| [T60](docs/plan/T60-refuse-bad-deletion-globs-and-guard-tests-removed-inside-kept-files.md) | Refuse bad deletion globs, and guard tests removed inside kept files | 5 Release | — | 3.5 |
| [T61](docs/plan/T61-split-plan-md-into-an-index-and-one-file-per-ticket.md) | Split Plan.md into an index and one file per ticket | 5 Release | — | 3 |
| [T62](docs/plan/T62-allow-deletions-is-the-only-route-and-a-bad-glob-is-fixable.md) | allow_deletions is the only route, and a bad glob is fixable | 5 Release | — | 2 |
| [T63](docs/plan/T63-progress-notes-live-in-ticket-files.md) | Progress notes live in ticket files; PROGRESS.md gets short entries | 5 Release | — | 2 |
| [T64](docs/plan/T64-the-same-notes-layout-in-managed-projects.md) | The same notes layout in managed projects | 5 Release | — | 2 |
| [T65](docs/plan/T65-a-disconnected-websocket-must-not-raise-on-close.md) | A disconnected websocket must not raise on close | 5 Release | — | 1.5 |
| [T67](docs/plan/T67-run-the-declared-smoke-command-as-a-gate.md) | Run the declared smoke command as a gate | 5 Release | T16 | 3 |
| [T68](docs/plan/T68-the-fastapi-react-template-s-smoke-recipe.md) | The fastapi-react template's smoke recipe | 5 Release | T67 | 3 |
| [T69](docs/plan/T69-the-planner-writes-criteria-anchored-to-real-values.md) | The planner writes criteria anchored to real values | 5 Release | T15 | 3.5 |
| [T70](docs/plan/T70-acceptance-tests-land-before-the-implementer.md) | Acceptance tests land before the implementer | 5 Release | T67, T69 | 4 |
| [T71](docs/plan/T71-classify-failures-stop-on-no-progress-format-by-code.md) | Classify a failure, fix the mechanical ones in code, stop when nothing improves | 5 Release | T13, T67 | 4 |
| [T72](docs/plan/T72-the-reviewer-reviews-scope-and-code-decides-the-verdict.md) | The reviewer checks scope too, and code decides the verdict | 5 Release | T12 | 3 |
| [T73](docs/plan/T73-coverage-ratchet-tolerance.md) | Coverage ratchet tolerance | 5 Release | T48 | 2 |
| [T74](docs/plan/T74-reserved-names-and-the-permission-line-in-the-context-pack.md) | Reserved names, and the permission line where the agent reads it | 5 Release | T46 | 2 |
| [T75](docs/plan/T75-the-agent-can-run-the-project-s-own-tests-in-the-sandbox.md) | The agent can run the project's tests in its sandbox, and an interrupted command is reported as interrupted | 5 Release | T55 | 5 |
| [T76](docs/plan/T76-unattended-mode.md) | Unattended mode | 5 Release | T67, T68 | 3.5 |
| [T78](docs/plan/T78-define-openai-compatible-endpoints-in-app-settings.md) | Define OpenAI-compatible endpoints in app settings | 3 Planner and Git | T27, T30, T82 | 2.5 |
| [T79](docs/plan/T79-every-role-s-agent-is-checked-before-a-run-and-losing-one-pauses-it.md) | Every role's agent is checked before a run, and losing one pauses it | 3 Planner and Git | T27, T30, T84, T91 | 3 |
| [T80](docs/plan/T80-unattended-mode-in-project-settings.md) | Unattended mode in project settings | 4 Desktop UI | T47, T76 | 2.5 |
| [T81](docs/plan/T81-the-claude-code-backend-sends-an-explicit-model.md) | The Claude Code backend sends an explicit model | 3 Planner and Git | T27 | 2.5 |
| [T82](docs/plan/T82-pick-a-model-from-a-list-and-test-it.md) | Pick a model from a list, and test it | 4 Desktop UI | T47, T27, T81 | 3.5 |
| [T83](docs/plan/T83-the-planner-names-the-interface-each-ticket-creates.md) | The planner names the interface each ticket creates | 3 Planner and Git | T69, T70 | 3 |
| [T84](docs/plan/T84-a-project-picks-an-endpoint-and-runs-use-it.md) | A project picks an endpoint and runs use it | 3 Planner and Git | T78 | 3 |
| [T85](docs/plan/T85-a-flag-set-on-an-action-clears-on-every-outcome.md) | A flag set on an action clears on every outcome | 4 Desktop UI | T32, T39, T40 | 3 |
| [T87](docs/plan/T87-the-origin-is-never-a-push-target-by-default.md) | The origin is never a push target by default | 5 Release | T43 | 2 |
| [T88](docs/plan/T88-repo-docs-are-read-safely-from-the-worktree.md) | Repo docs are read safely, from the worktree | 5 Release | T10 | 1.5 |
| [T90](docs/plan/T90-an-unchecked-acceptance-item-is-never-a-pass.md) | An unchecked acceptance item is never a pass | 5 Release | — | 1.5 |
| [T91](docs/plan/T91-a-provider-overload-pauses-the-run-instead-of-blocking-the-ticket.md) | A provider overload pauses the run instead of blocking the ticket | 5 Release | T71 | 5 |
| [T92](docs/plan/T92-an-acceptance-case-s-expected-list-matches-item-by-item.md) | An acceptance case's expected list matches item by item | 5 Release | T70 | 2 |
| [T96](docs/plan/T96-each-acceptance-run-starts-from-an-empty-database.md) | Each acceptance run starts from an empty database | 5 Release | T92 | 3 |
| [T93](docs/plan/T93-a-case-step-reads-an-id-from-a-list-by-a-named-field.md) | A case step reads an id from a list by a named field | 5 Release | T92 | 4 |
| [T99](docs/plan/T99-a-passing-case-tells-the-reviewer-and-a-changed-file-can-be-read-in-full.md) | A passing case tells the reviewer, and a changed file can be read in full | 5 Release | T72, T90 | 2 |
| [T100](docs/plan/T100-a-case-proves-the-whole-item-or-the-item-goes-to-the-reviewer.md) | A case proves the whole item, or the item goes to the reviewer | 5 Release | T99 | 3 |
| [T94](docs/plan/T94-cases-the-authoring-rules-refuse-are-withdrawn-and-shown.md) | Cases the authoring rules refuse are withdrawn and shown | 5 Release | T90, T92, T93, T100 | 4 |
| [T95](docs/plan/T95-the-automatic-block-resolver.md) | The automatic block resolver | 5 Release | T92, T90, T93 | 5 |
| [T97](docs/plan/T97-the-agent-declares-a-dependency-spoolhq-locks-it.md) | The agent declares a dependency, SpoolHQ locks it | 5 Release | T71 | 4 |
| [T98](docs/plan/T98-a-failed-command-is-not-a-denial.md) | A failed command is not a denial | 5 Release | T71 | 2.5 |
| [T110](docs/plan/T110-a-repo-s-origin-is-never-a-push-target-by-default.md) | A repo's origin is never a push target by default | 5 Release | T17, T43 | 3 |
| [T112](docs/plan/T112-a-repo-s-own-notes-files-are-never-rewritten.md) | A repo's own notes files are never rewritten | 5 Release | T64, T88 | 3.5 |
| [T113](docs/plan/T113-the-reviewer-can-use-the-coverage-report-as-evidence.md) | The reviewer can use the coverage report as evidence | 5 Release | T72, T73 | 2.5 |
| [T114](docs/plan/T114-items-the-reviewer-can-t-verify-no-longer-stop-an-unattended-run.md) | Items the reviewer can't verify no longer stop an unattended run | 5 Release | T72, T79, T95, T113 | 4 |
| [T115](docs/plan/T115-claude-code-s-login-is-found-and-a-failed-check-says-why.md) | Claude Code's login is found, and a failed check says why | 5 Release | T79 | 2.5 |
| [T116](docs/plan/T116-the-ticket-shows-who-stepped-in-and-what-they-said.md) | The ticket shows who stepped in, and what they said | 5 Release | T95, T114 | 4 |
| [T117](docs/plan/T117-the-run-and-the-cli-show-who-stepped-in.md) | The run and the CLI show who stepped in | 5 Release | T116 | 1.5 |
| [T118](docs/plan/T118-the-gates-run-in-a-sandbox-linux.md) | The gates run in a sandbox (Linux) | 5 Release | T79, T117 | 4 |
| [T119](docs/plan/T119-the-gates-run-in-a-sandbox-on-macos.md) | The gates run in a sandbox on macOS | 5 Release | T118 | 2.5 |
| [T120](docs/plan/T120-the-reviewer-sees-the-whole-product.md) | The reviewer sees the whole product | 5 Release | T114, T118 | 4 |
| [T101](docs/plan/T101-reference-images-reach-a-read-only-agent.md) | Reference images reach a read-only agent | 5 Release | T115 | 2.5 |
| [T102](docs/plan/T102-the-ui-spec-format-parse-validate-select.md) | The UI spec format: parse, validate, select | 5 Release | T101 | 2.5 |
| [T103](docs/plan/T103-the-design-run-writes-the-ui-spec-draft.md) | The design run writes the UI spec draft | 5 Release | T101, T102 | 4 |
| [T111](docs/plan/T111-the-design-run-starts-from-the-existing-ui.md) | The design run starts from the existing UI | 5 Release | T103 | 3 |
| [T121](docs/plan/T121-planning-runs-beside-the-tickets.md) | Planning runs beside the tickets, shows what it does, and can be cancelled | 5 Release | T103, T111 | 4.5 |
| [T122](docs/plan/T122-delete-a-project.md) | Delete a project | 5 Release | T121 | 2 |
| [T123](docs/plan/T123-the-plan-chooses-the-template-of-an-empty-project.md) | The plan chooses the template of an empty project | 5 Release | T121, T122 | 3 |
| [T124](docs/plan/T124-a-stack-without-a-template.md) | A stack without a template | 5 Release | T123 | 3 |
| [T104](docs/plan/T104-the-planner-assigns-screens-to-tickets.md) | The planner assigns screens to tickets | 5 Release | T103, T111 | 3 |
| [T105](docs/plan/T105-approval-commits-the-ui-spec.md) | Approval commits the UI spec and protects it | 5 Release | T103, T104 | 3 |
| [T106](docs/plan/T106-agents-get-the-screens-of-their-ticket.md) | Agents get the screens of their ticket | 5 Release | T104, T105 | 3 |
| [T107](docs/plan/T107-spec-tab-add-images-and-edit-the-ui-spec.md) | Spec tab: add images and edit the UI spec | 5 Release | T103, T105 | 4 |
| [T108](docs/plan/T108-add-ticket-names-its-screens.md) | Add ticket names its screens | 5 Release | T104, T106 | 2.5 |
| [T109](docs/plan/T109-the-smoke-check-confirms-the-app-shell.md) | The smoke check confirms the app shell on every page | 5 Release | T106, T129 | 3.5 |
| [T125](docs/plan/T125-the-planner-sizes-tickets-and-reads-the-template.md) | The planner sizes tickets by the work and reads the chosen template | 5 Release | T123 | 4 |
| [T126](docs/plan/T126-three-blocks-no-agent-could-solve.md) | Three blocks no agent could solve | 5 Release | T97, T120 | 4 |
| [T127](docs/plan/T127-no-progress-compares-what-failed.md) | "No progress" compares what failed, and Rust tests are recognised | 5 Release | T71, T126 | 2.5 |
| [T128](docs/plan/T128-the-implementer-can-build-rust-projects.md) | The implementer can build and test Rust projects | 5 Release | T118, T126 | 2 |
| [T129](docs/plan/T129-fewer-stops-that-need-a-person.md) | Fewer stops that need a person | 5 Release | T126, T127, T128 | 4 |
| [T130](docs/plan/T130-unblock-several-tickets-and-carry-on.md) | Unblock several tickets and carry on | 5 Release | T129 | 4 |
| [T131](docs/plan/T131-problems-show-up-while-planning.md) | Problems show up while planning, and checks judge fairly | 5 Release | T125, T128 | 4 |
| [T132](docs/plan/T132-claude-code-runs-any-command-in-its-sandbox.md) | Claude Code runs any command inside its sandbox | 5 Release | T131 | 3 |
| [T133](docs/plan/T133-a-git-repository-made-by-an-agent-never-runs-code.md) | A git repository made by an agent never runs code | 5 Release | T132 | 2 |
| [T134](docs/plan/T134-the-plan-covers-the-whole-task.md) | The plan covers the whole task and proves it with real values | 5 Release | T133 | 4 |
| [T135](docs/plan/T135-the-planner-says-what-it-understood.md) | The planner says what it understood, and sizes tickets by lines | 5 Release | T134 | 3 |
| [T136](docs/plan/T136-the-plan-has-one-layout.md) | The plan has one layout, in the repository or on the machine | 5 Release | T135 | 4 |
| [T137](docs/plan/T137-approving-and-editing-commit-the-plan.md) | Approving and editing commit the plan, and agents can't change it | 5 Release | T150, T156 | 4 |
| [T138](docs/plan/T138-done-comes-from-git-tags.md) | "Done" comes from the repository | 5 Release | T137 | 3 |
| [T139](docs/plan/T139-commands-from-a-repository-are-confirmed.md) | Commands from a repository are confirmed | 5 Release | T138 | 3 |
| [T140](docs/plan/T140-open-project.md) | Open project | 5 Release | T138, T139, T157, T159, T160 | 2.5 |
| [T141](docs/plan/T141-context-md-is-drafted-from-the-code.md) | CONTEXT.md is drafted from the code | 5 Release | T162 | 4 |
| [T142](docs/plan/T142-feature-briefs-and-planning-one-feature.md) | Feature briefs, and planning one feature | 5 Release | T137 | 4 |
| [T143](docs/plan/T143-add-feature-in-the-app.md) | New work in the app | 5 Release | T141, T142, T164, T165, T166 | 3.5 |
| [T144](docs/plan/T144-a-finished-feature-goes-into-context-md.md) | A finished feature goes into CONTEXT.md | 5 Release | T142 | 3 |
| [T145](docs/plan/T145-report-bug.md) | Report bug | 5 Release | T142, T143 | 3 |
| [T146](docs/plan/T146-a-bug-ticket-proves-the-bug.md) | A bug ticket proves the bug | 5 Release | T145 | 4 |
| [T147](docs/plan/T147-pictures-of-an-existing-app-for-the-design-run.md) | Pictures of an existing app for the design run | 5 Release | T141, T148 | 3 |
| [T148](docs/plan/T148-the-reviewer-sees-the-pages.md) | The reviewer sees the pages, and smoke fails on broken ones | 5 Release | T106, T109 | 4 |
| [T149](docs/plan/T149-small-improvements-and-leftover-faults.md) | Small improvements and leftover faults | 5 Release | T131 | 3.5 |
| [T150](docs/plan/T150-approved-tickets-come-from-the-repository.md) | Approved tickets come from the repository | 5 Release | T136 | 2 |
| [T151](docs/plan/T151-the-audit-of-a-repository.md) | The audit: what code measures | 5 Release | T141, T164 | 3 |
| [T152](docs/plan/T152-a-clean-up-plan-in-a-fixed-order.md) | A clean-up plan in a fixed order | 5 Release | T142, T151, T173 | 4 |
| [T153](docs/plan/T153-gates-for-pin-and-restructure-tickets.md) | Gates for pin and restructure tickets | 5 Release | T146, T152 | 4 |
| [T154](docs/plan/T154-rules-are-switched-on-last.md) | Rules are switched on last | 5 Release | T153 | 3 |
| [T155](docs/plan/T155-clean-up-in-the-app.md) | Clean up in the app | 5 Release | T143, T151, T152, T173 | 3 |
| [T156](docs/plan/T156-spoolhq-s-own-commits-reach-github.md) | SpoolHQ's own commits reach GitHub | 5 Release | T150 | 2.5 |
| [T157](docs/plan/T157-the-plan-isn-t-in-a-ticket-s-worktree.md) | The plan isn't in a ticket's worktree | 5 Release | T137 | 2.5 |
| [T158](docs/plan/T158-a-network-outage-pauses-the-run.md) | A network outage pauses the run | 5 Release | T138 | 3 |
| [T159](docs/plan/T159-a-project-can-move-its-plan.md) | A project can move its plan | 5 Release | T139, T157 | 2.5 |
| [T160](docs/plan/T160-moving-the-plan-in-the-app.md) | Moving the plan in the app | 5 Release | T159 | 2 |
| [T161](docs/plan/T161-licences-of-what-spoolhq-ships.md) | Licences of what SpoolHQ ships | 5 Release | — | 2.5 |
| [T162](docs/plan/T162-spoolhq-brings-graphify.md) | SpoolHQ brings Graphify | 5 Release | T140, T163 | 3 |
| [T163](docs/plan/T163-open-project-in-the-app.md) | Open project in the app | 5 Release | T140 | 2.5 |
| [T164](docs/plan/T164-context-md-from-the-code-in-the-app.md) | CONTEXT.md from the code, in the app | 5 Release | T141 | 2.5 |
| [T165](docs/plan/T165-the-design-run-looks-only-at-a-features-screens.md) | The design run looks only at a feature's screens | 5 Release | T142 | 3.5 |
| [T166](docs/plan/T166-discard-a-feature-and-the-features-routes.md) | Discard a feature, and the features' routes | 5 Release | T142 | 2 |
| [T167](docs/plan/T167-discarding-a-feature-puts-the-ui-draft-back.md) | Discarding a feature puts the UI draft back | 5 Release | T165, T166 | 1.5 |
| [T168](docs/plan/T168-remove-the-drafting-of-single-tickets.md) | Remove the drafting of single tickets | 5 Release | T143 | 1.5 |
| [T169](docs/plan/T169-group-the-tickets-by-feature.md) | Group the tickets by feature | 5 Release | T143 | 1.5 |
| [T170](docs/plan/T170-opening-a-project-is-never-blocked.md) | Opening a project is never blocked | 5 Release | T140, T143 | 3 |
| [T171](docs/plan/T171-a-setup-ticket-for-existing-code.md) | A setup ticket for existing code | 5 Release | T170 | 3.5 |
| [T172](docs/plan/T172-a-line-for-a-plan-that-stayed-here.md) | A line for a plan that stayed here | 5 Release | T170 | 1 |
| [T173](docs/plan/T173-the-audit-what-an-agent-reads.md) | The audit: what an agent reads | 5 Release | T151 | 3.5 |
| [T174](docs/plan/T174-the-audit-secrets-in-gits-history.md) | The audit: secrets in git's history | 5 Release | T151 | 1.5 |
| [T175](docs/plan/T175-a-run-never-gets-stuck.md) | A run never gets stuck | 5 Release | T173 | 3 |
| [T176](docs/plan/T176-effort-per-role.md) | Effort per role | 5 Release | T81, T82 | 3 |
| [T177](docs/plan/T177-acceptance-cases-dont-depend-on-each-other.md) | Acceptance cases don't depend on each other | 5 Release | T96, T95 | 3 |
| [T178](docs/plan/T178-bigger-tickets-as-a-setting.md) | Bigger tickets, as a setting | 5 Release | T135 | 3 |
|  | **Total** |  |  | **474** |

Critical path, if tickets ran in parallel: T01 → T02 → T04 → T05 → T06 → T13 → T19 → T20 → T32 → T47 → T82 → T78 → T84 → T79 → T115 → T101 → T102 → T103 → T111 → T121 → T122 → T123 → T125 → T131 → T132 → T133 → T134 → T135 → T136 → T150 → T156 → T137 → T138 → T139 → T159 → T160 → T140 → T163 → T162 → T141 → T164 → T143 → T145 → T146 → T153 → T154 → T26 (135.5 h). T164 → T151 → T173 → T152 → T153 is as long as the way over T143, T145 and T146. T175 depends on T173, T176 on T81 and T82, T177 on T96 and T95, and T178 on T135, and none of them holds anything up, so they aren't on the path.

Order of work: T136 → T150 → T156 → T137 → T138 → T139 → T157 → T159 → T160 → T158 → (try it on a real project) → T140 → T163 → T162 → T141 → T164 → T142 → T166 → T165 → T143 → T170 → T171 → T172 → T169 → T167 → T145 → T146 → T151 → T173 → T175 → T177 → T178 → T176 → T152 → T153 → T154 → T155 → T174 → T144 → T148 → T147 → T149 → T74 → T168 → T161 → T53 → T119 → T26.

## Phase 0 — Scaffolding

Three tickets get the daemon, CLI and desktop shell running and talking to each other. No orchestration logic yet.

## Phase 1 — Project model and ticket store

Four tickets define what a project and a ticket are, on disk and in the database. Everything later reads and writes through these.

## Phase 2 — Single-agent run loop

Seven tickets take one ticket from ready to merged with no human in the loop. This phase is the product and gets the most tests. It ends at milestone M1: the tool can implement its own remaining tickets.

&#91;embedded content: run loop for one ticket · T08–T14, with the T18 merge policy\]

Gates and review each loop back to the implementer with their findings; only a ticket that passes both, and trips no merge-policy rule, merges without you.

## Phase 3 — Planner, templates and GitHub delivery

Sixteen tickets add the parts around the loop: turning a spec into tickets, starting projects from templates, delivering through GitHub, more agent backends, custom OpenAI-compatible endpoints, a check that every role's agent can run, the code graph, agent notes written by code, that notes layout in templates and old projects with a file-size gate for every project, and quality gates that keep weakened tests, secrets and unreviewed dependencies off main. From here the orchestrator implements its own tickets while you review.

## Phase 4 — Desktop UI (v0 screens)

Twenty-six tickets put a minimal face on the daemon, package it and keep it up to date: two screens (Home and the project panel, with its Settings tab), a ticket drawer and three dialogs, as specified in `screens-prompt-v0.md`. The full 16-screen design in `screens-prompt.md` is the v0.2 target. Everything here already works from the CLI.

## Phase 5 — Tracker, dogfood and release

One hundred and nine tickets connect ClickUp, build a benchmark from the hand-built dashboard, prove the tool on it, fix what the dogfood run found (T54–T60; T54, T55 and T56 land before it resumes), split this plan into one file per ticket (T61), move progress notes into those files (T63), give managed projects the same notes layout (T64), keep a vanished event-stream client out of the error log (T65), and publish v0.1.0 (milestone M2). Dogfood run 2 then produced a second fix wave (T67–T75): a stack-neutral smoke gate and the first template recipe that fills it (T67, T68), acceptance tests written from the project's own data before the implementer starts (T69, T70), failure classification and a no-progress stop in the run loop (T71), a reviewer that checks scope with the verdict computed by code (T72), and four smaller corrections (T73–T75). The existing-repo onboarding audit added two more: the origin is never a push target unless chosen (T87), and the repository's notes reach a prompt only from the worktree, with no symlink followed (T88). The block-resolution analysis added seven: an unchecked acceptance item is never a pass (T90), a provider overload pauses instead of blocking (T91), expected lists match item by item, each acceptance run starts from an empty database, and a step can read an id from a list by a field (T92, T96, T93), cases the authoring rules refuse are withdrawn and shown (T94), and an automatic resolver, off by default and for unattended runs only, that edits only acceptance cases, "Done when" items and the note to the implementer, recorded and reversible (T95). The dependency investigation added one: the agent declares a dependency in its manifest and SpoolHQ approves, locks and commits it, refusing a hand-edited lockfile (T97). A follow-up to T87 makes every push respect the repo's own `pushurl` and says up front what is pushed where (T110), and SpoolHQ keeps its notes in its own folder when a repo has notes files of its own (T112). A follow-up to T72 and T73 lets the reviewer prove an item that states a coverage figure with the report the test gate wrote (T113). A follow-up to T72 and T95 gives the reviewer and the resolver the spec, and lets an unattended run merge a ticket whose only open items couldn't be verified (T114). A follow-up to T79 finds every documented Claude Code login and never calls a failed check "not logged in" (T115). A follow-up to T95 and T114 shows on each ticket who stepped in, what they said and which rule was skipped to merge it (T116), and shows the same in the Run tab and the CLI, with what you approved or rejected (T117). The gates, which run code the agent wrote, get a sandbox of their own on Linux (T118) and macOS (T119). A follow-up to T72 and T114 shows the reviewer the product around a ticket, and a change that copies, breaks or contradicts the rest of it goes back with the fix, or to the open ticket that covers it (T120). A design run before the planner writes one UI spec for the whole plan, from the user's screenshots and the UI that is already there, so that pages built by separate agents fit together (T101, T102, T103, T111), and the planner says in fields which ticket builds which screen, so that code can check it (T104). Approving the plan commits the spec, and no ticket can change it (T105), and the implementer and the reviewer of a ticket get its screens (T106); this lands before the dogfood run resumes. The user adds the screenshots and edits the UI spec in the app's Spec tab (T107), and a ticket added later can name its screens too (T108). Planning then runs beside the tickets, shows its steps, the agent's latest actions and the finished UI spec, and can be cancelled (T121). A project can be deleted, with its repository only when asked (T122). A project from an empty repository can be planned from its spec alone: the plan chooses a built-in template and approving it applies the template (T123), or it names a stack that its first ticket sets up (T124). The planner makes as few tickets as the work allows, and reads the chosen template's files before it plans on them (T125). Three blocks that no agent could solve are gone: a dependency inside the repository needs no version, a broken manifest reaches the agent, and a ticket may replace a decision (T126). A retry that fails on another test is no longer taken for no progress, and failing Rust tests are named (T127). In a Rust project the implementer finds the installed crates, so it can build and test what it writes (T128). A ticket goes on while its reviews are solved one by one, the resolver can send unfinished work back, and a broken SpoolHQ pauses the run (T129). Several blocked tickets are unblocked at once while Run all goes on, and new projects start with the user's own backend and model (T130). The smoke check confirms the shared app shell on every page that has to be there (T109). Items that need a command nobody runs and files that aren't in the repository show up while planning, cancelled work is kept, and the test guard and the lockfile checks judge a rename, a Rust test and a build's own `Cargo.lock` fairly (T131). An implementer on Claude Code runs any command inside its sandbox, with git read-only (T132). These land before M2. T133 keeps a git repository that an agent or a check makes inside the worktree from running code through SpoolHQ's own git. T134 checks a plan against the whole task: every part has an item or a reason, every declared route is tested, and tickets that read the user's data are proved with values from it. T135 shows how the planner read the task, its own assumptions first, before anyone approves the plan, and sizes tickets by changed lines. T136 to T139 put the plan into the repository, where approving it is a commit, "done" comes from the repository's history and someone else's commands are confirmed before they run. T140 to T147 give Home one entry, Open project, and let a project grow by Add feature and Report bug, with a `CONTEXT.md` that describes what the product does today. T170 opens existing code without commands, with uncommitted changes or with a failing test, and T171 adds install, lint and test where there are none. T148 shows the reviewer pictures of the pages and fails smoke on broken ones, and T149 collects small improvements and leftover faults. T151 to T155 add Clean up, a kind of New work: an audit of what code measures and, in T173, of what an agent reads (T174 adds the secrets in git's history), a plan in a fixed order, gates that keep the app's behaviour, and the rules switched on last. T156 pushes SpoolHQ's own commits to GitHub, so a ticket with acceptance cases no longer blocks there. T157 keeps the plan's files out of a ticket's worktree. T159 moves a plan into the repository and back, and T160 brings that to the app. T158 pauses a run over a network outage instead of blocking its tickets, T175 makes sure that no error in SpoolHQ leaves a run stuck, T176 gives each role its own effort level, T177 starts every acceptance case with an empty app, T178 makes tickets bigger and their size a setting, and T161 checks the licences of everything SpoolHQ ships.

## Later phases

Not estimated yet; each gets its own ticket plan after v0.1.0. The v1 interfaces are designed so these slot in without rewrites.

| Phase | What it adds | Builds on |
| --- | --- | --- |
| 6 Docker execution | The agent runs in a container with the worktree bind-mounted, so code changes stay on your machine; network allowlist; secrets from an env file, not the command line | AgentRunner (T09) |
| 7 Parallel agents | Several independent ready tickets at once; a merge queue integrates one at a time; a conflict re-runs the ticket on the new main | Scheduler (T06), integration (T14) |
| 8 Trackers | Two-way ClickUp sync, a Jira adapter, and webhook intake so a new tracker task can start a run | TrackerAdapter (T24) |
| 9 More agents | Aider and other coding agents behind the same runner interface; Antigravity CLI (replaces Gemini CLI, closed source; check its headless mode and sandbox first) | AgentRunner (T09) |
| 10 Template registry | A shared index of community templates, versioned and contract-checked | Template library (T16) |
| 11 Full desktop UI | The 16-screen design in screens-prompt.md: Inbox, Overview, History, plan graph, Templates and Settings screens, global run bar | v0 screens (T20–T22) |

## Definition of done, risks and open questions

**Every ticket, before merge**

- [ ] Its "Done when" boxes are all ticked
- [ ] New logic has tests; `just test` is green in CI
- [ ] Lint and format pass
- [ ] The pull request lists what changed and any decision worth adding to `DECISIONS.md`

**Risks and fallbacks**

| Risk | Effect | Fallback |
| --- | --- | --- |
| The agent loops on a ticket it cannot solve | Cost rises, nothing merges | Per-ticket budget and retry limits in `project.yaml`; blocked when they run out |
| The agent runs a harmful command before Docker exists | Damage outside the worktree | Command allowlist and path hook (T09); Docker in Phase 6 |
| Planner tickets are too large or vague | The implementer fails repeatedly | Size rules in the planner prompt; the approval gate (T21); split tickets from the board |
| The PyInstaller sidecar breaks on one OS | T23 overruns | Ship the daemon as a pip package with `orch serve` and let the app connect to it |
| The Kontora spike shows Phase 2 already exists | Duplicate work | Build on Kontora; contribute the planner, templates, merge policy and UI |
| Running short of time | The release slips | Cut in this order: past-runs list in the Run tab, the tray icon (T49; closing the window then quits the daemon), Windows build. Never cut gates, the reviewer, the merge policy or crash recovery |

**Open questions**

- Answered: tickets can live in the repository under `.spoolhq/` or in the workspace, per project. See [the design page](docs/design/open-project-and-the-plan-in-the-repository.md#where-things-live).
- Default merge policy: merge directly unless a rule triggers, or open a PR unless the ticket is marked trivial?
- Should the reviewer use a different model from the implementer, to reduce shared blind spots?
- Project and CLI name before the first public commit; `orch` is a placeholder.
- Licence: Apache-2.0 is assumed. AGPL would keep forks open but slows adoption.

## Sources

Tool pages checked on 17 Oct 2026: [Kontora](https://pkg.go.dev/github.com/worksonmyai/kontora@v0.13.0), [Task Master](https://github.com/codeinout22/claude-task-master), [OpenAI Symphony](https://www.heyuan110.com/posts/ai/2026-03-05-openai-symphony-autonomous-coding/), [Vibe Kanban](https://github.com/BloopAI/vibe-kanban), [Vibe Kanban shutdown notice](https://vibekanban.com/blog/shutdown), [Claude Squad](https://claudeskills.info/harness/claude-squad/).
