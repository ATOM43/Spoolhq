### T176 · Effort per role

Each role (planner, implementer, reviewer) can have its own effort level, in `project.yaml` and in the app. *Depends on: T81, T82 · 3 h*

Scope:

- **The setting** `agents.<role>.effort`, optional, checked against the backend the role really uses. None with a named endpoint or a `base_url`. A file without it stays as it is.
- **Passing it on**: `--effort <level>` for Claude Code and the Agent SDK, `-c model_reasoning_effort="<level>"` for Codex. Every agent that uses a role's runner follows that role.
- **Showing it**: `Started` carries it and is stored with the run; the transcript and `spool agents --project <name>` show it.
- **The app**: a select below each role's model, which Test uses too.
- Out of scope: a setting for single agents such as the design run, and one in the defaults for new projects.

Done when:

- [x] Each role can have its own effort, in `project.yaml` and in the app
- [x] A project without the setting runs exactly as before
- [x] A level that the backend doesn't know is refused before a run starts
- [x] The effort that was asked for is recorded and shown with the run
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

The levels are in `EFFORT_LEVELS` (`services/agents/backends.py`); `Agents` checks each role's against them, and `GET /api/agents` hands them to the app. `make_runner` takes the effort like the model. `Started` is stored as the new event `agent.started` with the agent's role. The app showed a run's model nowhere, so the transcript has a row for it. The line under "Describe it from the code" shows the planner's effort next to its model.

**Three real requests** with Test's prompt (Claude Code 2.1.358, Codex 0.179.0): `claude-opus-5-6` at `low` worked; `gpt-6-luna` at `low` worked; `gpt-6-luna` at `ultra`, which its catalog entry doesn't list, worked as well, so there was no error to see. A local stub server in place of the provider then showed what each CLI sends: Codex turns `ultra` into `max` and sends every other word as it is, and Claude Code sends `low` although the daemon's environment had `CLAUDE_CODE_EFFORT_LEVEL=max`.

**Worth knowing:** Codex's catalog lists `max` for all its models, which the setting doesn't offer.

**Not recorded with a run:** the planner's agents that write acceptance cases, draft tickets, describe a project, audit it or resolve blocks. Their other events aren't stored either.

**Not checked:** what Codex's server answers for a level it refuses, the Agent SDK with a real key, and the select in a real window. Decision 1096.
