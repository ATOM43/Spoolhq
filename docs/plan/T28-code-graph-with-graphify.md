### T28 · Code graph with Graphify

A map of the codebase that stays current, so the agent finds the right files without re-reading the repo. *Depends on: T14, T16 · 2.5 h*

- Graphify is optional and external (tested with 0.9.92). Without it, or when it fails or passes 120 s, runs carry on without a map; `spool agents` shows whether it is found.
- In the run's worktree, before the first attempt and before a retry only if the code changed, Graphify builds or incrementally updates the graph, offline and code-only. The cache is kept once per project in `<workspace>/.spoolhq/codegraph/`, saved atomically, rebuilt when an update fails or Graphify's version changes, and locked. It is never inside the repository and never committed by SpoolHQ.
- The report's summary goes into the implementer's and planner's prompts as a "Code map" block, escaped, counted against the context budget, capped by `context.code_map_chars` (0 turns it off) and trimmed least connected first. The reviewer doesn't get it. Graphify's own hooks are never installed, and AI labels are left for later.

Done when:

- [ ] The implementer and planner get a trimmed code map when Graphify is installed
- [ ] The per-project cache is updated incrementally, saved atomically and rebuilt when broken
- [ ] Runs work unchanged when Graphify is missing, fails or times out
- [ ] Nothing from the graph is committed by SpoolHQ

## Progress

## T28 · Code graph with Graphify

- Step 0: the code graph ticket is T28 in `Plan.md` (two tickets were numbered T27); still 30 tickets and 76 h. The flaky Agent SDK run-loop test was a fixture race (assistant lines without `model`): fixed in the transcript helpers, with a regression test.
- `services/codegraph/` (new): finds Graphify (tested 0.9.92, optional), runs it offline (`GRAPHIFY_BACKEND=none`, code-only, allowlisted environment, 120 s) and keeps one cache per project in `<workspace>/.spoolhq/codegraph/`: a full build first, then incremental updates, saved atomically behind a pointer, locked, rebuilt when an update fails or the version changes.
- The implementer's and planner's prompts get a "Code map" block (the report's summary, escaped, in the context budget, capped by `context.code_map_chars`, default 8,000, least connected communities cut first); the reviewer doesn't. Built in the worktree before the first attempt and again before a retry only if the code changed. `implementer_prompt` moved to `runloop/prompting.py`.
- `graphify-out/` is build junk for the integrator; `spool agents` shows Graphify; the fastapi-react template's `CLAUDE.md` mentions the map.
- Real run: on SpoolHQ's repo a full build takes 5.6 s and an update 3.3 s. In the hello ticket, 6 calls and 18,265 weighted tokens with the map against 8 and 21,035 without it (one run each).
- Docs: `codegraph.md` (new), `context.md`, `run-loop.md`, `planner.md`, `agents.md`, `integration.md`, `project-yaml.md`, `architecture.md`; DECISIONS 284–290.

## T28 follow-up

- Agent SDK: a stdout line the SDK can't parse is withheld from it, still seen by SpoolHQ's parser, and reported as a `StreamWarning` event (line cut to 500 characters). The run reads on to its result, independent of timing (0 failures in 200 parallel runs). A skipped result line closes stdin itself. Without a result, the error names the parse error and line. Codex needed no change.
- Integrator: files in junk folders that the default branch tracks (a committed `graphify-out/`) are committed and named in an info log event; untracked ones are still left out.
- Windows env: already complete in the shared `allowed_env` (`TEMP`/`TMP` are common, `SYSTEMROOT` etc. Windows-only); tests added, no code change.
- `spool prompt show` ends with `Code map: not included here (built only during runs).`
- Docs: `agents.md`, `codegraph.md`, `integration.md`; DECISIONS 291–294.
