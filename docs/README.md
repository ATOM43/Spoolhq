# docs

User and developer documentation will live here: architecture, the daemon API, the project and ticket file formats, and guides for writing specs and templates.

- [architecture.md](architecture.md): code layout and layer rules
- [project-yaml.md](project-yaml.md): the `project.yaml` reference
- [ticket-format.md](ticket-format.md): the ticket file format
- [ui-spec.md](ui-spec.md): the UI spec format and its problem codes
- [design/open-project-and-the-plan-in-the-repository.md](design/open-project-and-the-plan-in-the-repository.md): the design of Open project, Add feature, Report bug and the plan in the repository (T136 to T147, not built yet)
- [plan/README.md](plan/README.md): SpoolHQ's own plan: `Plan.md` index and one file per ticket
- [scheduler.md](scheduler.md): plan checks, status changes and scheduling
- [planner.md](planner.md): from the spec to draft tickets, re-planning and approval
- [templates.md](templates.md): project templates, their contract, the no-trust rule and the contract check
- [runs.md](runs.md): the run log and event bus
- [git.md](git.md): worktrees, branches and git recovery
- [agents.md](agents.md): the agent runner, the Claude Code backend and its policy
- [codegraph.md](codegraph.md): the code map in the prompt, the Graphify that SpoolHQ downloads for it, and its per-project cache
- [audit.md](audit.md): the audit: what code measures in a project, its findings and the comparison with the one before
- [gates.md](gates.md): the install, lint and test gates
- [review.md](review.md): the reviewer agent and its verdict
- [run-loop.md](run-loop.md): the run loop: retries, pause, resume, cancel and the integration seam
- [integration.md](integration.md): merging an approved ticket into the local default branch
- [github.md](github.md): GitHub delivery: direct pushes, pull requests, the token and polling
- [merge-policy.md](merge-policy.md): when an approved ticket needs a person: the rules, pull requests and local approval
- [api.md](api.md): the daemon's REST API, ETags, paging and the event WebSocket
- [testing.md](testing.md): running and writing tests
- [benchmarks/README.md](benchmarks/README.md): benchmark rules and the scoring script
- [packaging.md](packaging.md): the bundled daemon: building it, what's left out, how the app finds or starts it, agent CLIs on `PATH`
