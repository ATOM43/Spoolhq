# Decisions

Read this index, then open only the area files your ticket touches. Each line is `number · title · area file`; the entry, with its reason, is in the area file.

Adding a decision: append it to the bottom of its area file, numbered after the highest number here, then add its line at the bottom of this index. To change a decision, add a new one that supersedes it. `just lint` (`scripts/check_decisions.py`) checks that the two agree.

001 · Name: SpoolHQ · docs/decisions/core.md
002 · UI: Tauri 2 + React + TypeScript. · docs/decisions/desktop.md
003 · Separate Python daemon (FastAPI). · docs/decisions/core.md
004 · CLI: Typer. · docs/decisions/core.md
005 · Agent runtime: Claude Agent SDK behind an `AgentRunner` interface. · docs/decisions/agents.md
006 · Storage: files for projects and tickets, SQLite for run history. · docs/decisions/core.md
007 · Stack templates: Copier. · docs/decisions/projects-tickets.md
008 · Only the planner, implementer and reviewer are LLM agents; everything else is plain code. · docs/decisions/agents.md
009 · Local git first, GitHub optional. · docs/decisions/git-github.md
010 · Licence: Apache-2.0. · docs/decisions/core.md
011 · TypeScript pinned to 6.0.3, not 7.x. · docs/decisions/desktop.md
012 · `.gitattributes` forces LF line endings. · docs/decisions/core.md
013 · ruff's `S` (security) rules are on. · docs/decisions/core.md
014 · `uv sync --locked` everywhere. · docs/decisions/core.md
015 · The justfile's Windows shell is `powershell.exe`, not `pwsh`. · docs/decisions/core.md
016 · The GitHub repo is `ATOM43/spoolhq`. · docs/decisions/git-github.md
017 · The daemon binds to 127.0.0.1 only, with no override. · docs/decisions/core.md
018 · Local auth is a bearer token in `~/.spoolhq/token` (mode 0600, folder 0700). · docs/decisions/core.md
019 · `GET /api/health` needs no token. · docs/decisions/core.md
020 · Requests whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>` get 400. · docs/decisions/core.md
021 · Logs are JSON lines from stdlib `logging` with a small formatter, no logging dependency. · docs/decisions/core.md
022 · Runtime dependencies are pinned exactly in `pyproject.toml`, like the dev tools. · docs/decisions/core.md
023 · The CLI's HTTP client ignores proxy environment variables (`trust_env=False`). · docs/decisions/api.md
024 · The daemon token stays in Rust. · docs/decisions/desktop.md
025 · No HTTP plugin; the scope lives in the command. · docs/decisions/desktop.md
026 · Strict CSP. · docs/decisions/desktop.md
027 · Settings uses the native `<dialog>`, not Radix Dialog. · docs/decisions/desktop.md
028 · Fonts are bundled with `@fontsource`, no CDN. · docs/decisions/desktop.md
029 · shadcn/ui components use SpoolHQ's token names · docs/decisions/desktop.md
030 · Status rules. · docs/decisions/desktop.md
031 · The app reads the port like the daemon: · docs/decisions/desktop.md
032 · Rust is pinned like the rest: · docs/decisions/desktop.md
033 · `@tanstack/react-query` is pinned to 5.104.3, not 5.104.4. · docs/decisions/desktop.md
034 · Backend layering: `core` → `services` → `api`/`cli`, enforced by import-linter. · docs/decisions/core.md
035 · Frontend: Feature-Sliced Design, enforced by lint. · docs/decisions/desktop.md
036 · `core/logs.py` keeps its name · docs/decisions/core.md
037 · Design tokens live in `shared/styles/tokens.css`; · docs/decisions/desktop.md
038 · `unrs-resolver`'s install script is not run · docs/decisions/desktop.md
039 · `project.yaml` is read and written with ruamel.yaml in round-trip mode. · docs/decisions/projects-tickets.md
040 · `spool init` builds the workspace in a temp folder next to the target and renames it into place. · docs/decisions/projects-tickets.md
041 · Project names are slugs: `^[a-z0-9][a-z0-9-]{0,62}$`, checked with `fullmatch`. · docs/decisions/projects-tickets.md
042 · CLI commands for local file operations call services directly; the daemon is not needed. · docs/decisions/projects-tickets.md
043 · `repo` in `project.yaml` must be an absolute path or start with `~`. · docs/decisions/projects-tickets.md
044 · 85% line-coverage floor on the daemon, enforced in CI · docs/decisions/core.md
045 · A ticket's body is kept as the exact original text and never re-rendered. · docs/decisions/projects-tickets.md
046 · Saving a ticket rewrites only the frontmatter lines of keys that changed. · docs/decisions/projects-tickets.md
047 · The editor for `spool tickets edit` runs as an argument list. · docs/decisions/projects-tickets.md
048 · Ticket frontmatter is validated in Pydantic's strict mode. · docs/decisions/projects-tickets.md
049 · `spool tickets edit` keeps its backup as a hidden `tickets/.<file>.bak` · docs/decisions/projects-tickets.md
050 · Round-trip fixtures are marked `-text` in `.gitattributes` · docs/decisions/projects-tickets.md
051 · `git.remote` follows GitHub's naming rules. · docs/decisions/git-github.md
052 · The transition table in `services/scheduler/transitions.py` is the only source of truth for status changes. · docs/decisions/projects-tickets.md
053 · Setting the status a ticket already has is a no-op, not an error. · docs/decisions/projects-tickets.md
054 · Ties on the critical path go to the lower ticket ids, compared from the start of the chain, and hours are summed as decimals. · docs/decisions/projects-tickets.md
055 · The scheduler refuses an invalid plan. · docs/decisions/projects-tickets.md
056 · Cycles are found by a depth-first walk in id order, one cycle per back edge, each rotated to start at its lowest id. · docs/decisions/projects-tickets.md
057 · Arrows in plan output point in work order · docs/decisions/projects-tickets.md
058 · CLI forces UTF-8 on stdout/stderr. · docs/decisions/core.md
059 · Run history is stdlib `sqlite3` in WAL mode with `synchronous=NORMAL`, no ORM. · docs/decisions/runloop.md
060 · Schema migrations are an ordered list of SQL scripts tracked by `PRAGMA user_version`. · docs/decisions/runloop.md
061 · Events are append-only, enforced by triggers. · docs/decisions/runloop.md
062 · Attempt numbers count per ticket across all its runs, and each attempt has its own folder `runs/<ticket>/<NNN>/`. · docs/decisions/runloop.md
063 · Cost is stored as integer micro-USD (`cost_micro_usd`). · docs/decisions/runloop.md
064 · The event bus is synchronous and bounded, with lag-and-resync instead of back-pressure. · docs/decisions/runloop.md
065 · Persist before publish. · docs/decisions/runloop.md
066 · Crash recovery is by daemon instance, made safe by a single-instance lock. · docs/decisions/runloop.md
067 · Recovery touches only the database. · docs/decisions/runloop.md
068 · `spool runs` reads `state.db` directly, read-only. · docs/decisions/runloop.md
069 · An empty attempt folder left by an attempt that never committed is reused. · docs/decisions/runloop.md
070 · The daemon finds workspaces with `list_workspaces(projects_dir)` · docs/decisions/projects-tickets.md
071 · One worktree per run, not per attempt. · docs/decisions/git-github.md
072 · SpoolHQ owns only the branches it marked. · docs/decisions/git-github.md
073 · A new worktree needs a strictly clean main repository, untracked files included. · docs/decisions/git-github.md
074 · SpoolHQ's own commits use `--no-verify`. · docs/decisions/git-github.md
075 · No fetch or push until T17. · docs/decisions/git-github.md
076 · git 2.36 or newer. · docs/decisions/git-github.md
077 · Startup recovery keeps the worktrees of blocked and awaiting-approval runs. · docs/decisions/git-github.md
078 · Ticket status reconciliation is still owed by T13. · docs/decisions/git-github.md
079 · The ticket id pattern moved to `core/ids.py`. · docs/decisions/core.md
080 · The worktree root is a setting, `worktrees_dir` · docs/decisions/git-github.md
081 · `run_git` also removes `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and the other repository-location variables, and gives git an empty stdin. · docs/decisions/git-github.md
082 · Commits run with `user.useConfigOnly=true`. · docs/decisions/git-github.md
083 · Only entries named like a ticket id, directly under `<root>/<project>/`, are SpoolHQ's. · docs/decisions/git-github.md
084 · SpoolHQ's git calls never run repository hooks. · docs/decisions/git-github.md
085 · SpoolHQ's git calls never sign. · docs/decisions/git-github.md
086 · A Graphify code graph is committed in `graphify-out/` for agent context. · docs/decisions/codegraph.md
087 · Daemon tests mirror the source layout. · docs/decisions/core.md
088 · The agent policy is enforced by Claude Code, in four layers; SpoolHQ builds the configuration and verifies it took effect. · docs/decisions/agents.md
089 · The allowlist is the project's stack commands plus read-only git, two rules per command. · docs/decisions/agents.md
090 · The OS sandbox is required. · docs/decisions/agents.md
091 · No network for the agent's commands in v1 · docs/decisions/agents.md
092 · Sandboxed commands may not read the usual credential files or the SpoolHQ home: · docs/decisions/agents.md
093 · The `claude` process gets only an allowlisted environment. · docs/decisions/agents.md
094 · The prompt goes on stdin, never as an argument. · docs/decisions/agents.md
095 · A usage limit is an outcome, not a failure. · docs/decisions/agents.md
096 · Cost and tokens. · docs/decisions/agents.md
097 · Claude Code 2.1.259 or newer. · docs/decisions/agents.md
098 · The adapter also accepts the `default` permission mode in `init`. · docs/decisions/agents.md
099 · The `init` message is checked before anything else is believed. · docs/decisions/agents.md
100 · `Glob` and `Grep` are in `--tools` and `--allowedTools`, and the settings include `disableAllHooks: true`. · docs/decisions/agents.md
101 · `FileEdit` comes from a successful tool result, not the tool call. · docs/decisions/agents.md
102 · A worktree must not contain the user's home, the SpoolHQ home or a denied path, or sit inside one. · docs/decisions/agents.md
103 · `ClaudeCliRunner`'s `platform` parameter only changes `detect()`'s sandbox rules. · docs/decisions/agents.md
104 · SpoolHQ cleans up after Claude Code's env scrub. · docs/decisions/agents.md
105 · Prompts are Jinja2 templates in a `SandboxedEnvironment` · docs/decisions/runloop.md
106 · Untrusted text is only ever a template variable, never template source. · docs/decisions/runloop.md
107 · Every untrusted input sits in its own tag block, and its closing tag is escaped inside it. · docs/decisions/runloop.md
108 · The default template is package data · docs/decisions/runloop.md
109 · Prompt overrides live in the workspace, `<workspace>/prompts/implementer.md.j2`, · docs/decisions/runloop.md
110 · The prompt budget counts characters, not tokens: · docs/decisions/runloop.md
111 · The progress note comes back in the agent's final message, · docs/decisions/runloop.md
112 · The prompt is deterministic and machine-neutral: · docs/decisions/runloop.md
113 · Trim order and caps: · docs/decisions/runloop.md
114 · The previous attempt comes first after the rules, before the ticket, · docs/decisions/runloop.md
115 · `services/context` keeps its own copy of the read-only git commands · docs/decisions/runloop.md
116 · `RenderedPrompt.cuts` prefixes each note with its file · docs/decisions/runloop.md
117 · When a block's measured overhead is a few characters off after a cut · docs/decisions/runloop.md
118 · Supersedes 5: agents run through the Claude Code CLI (see 88), · docs/decisions/agents.md
119 · Supersedes the keep rule of 77: startup recovery also keeps the worktrees of interrupted runs. · docs/decisions/git-github.md
120 · Claude Code's own files are denied to sandboxed commands: · docs/decisions/agents.md
121 · `default_branch` must be a branch name, not any revision. · docs/decisions/git-github.md
122 · Each workspace's event bus starts at the database's last event id. · docs/decisions/runloop.md
123 · `RunResult.summary` keeps the end of the agent's final message, · docs/decisions/agents.md
124 · The `claude` environment also passes the lower-case proxy variables, `NODE_EXTRA_CA_CERTS` and `SSL_CERT_FILE` · docs/decisions/agents.md
125 · `spool serve` has no `--port` option; · docs/decisions/core.md
126 · Shared helpers have one copy: · docs/decisions/core.md
127 · No source file over 500 lines. · docs/decisions/core.md
128 · Gates never use a shell. · docs/decisions/runloop.md
129 · Gates get a scrubbed environment: · docs/decisions/runloop.md
130 · Known gap: gates have no filesystem isolation yet. · docs/decisions/runloop.md
131 · Install → lint → test. · docs/decisions/runloop.md
132 · Timeouts and stopping. · docs/decisions/runloop.md
133 · Output is cleaned and capped while it streams. · docs/decisions/runloop.md
134 · The excerpt keeps the first failure: · docs/decisions/runloop.md
135 · The first failure line · docs/decisions/runloop.md
136 · Failing test names are extracted deterministically, · docs/decisions/runloop.md
137 · "Done when" items run nothing. · docs/decisions/runloop.md
138 · `services/gates` returns T10-shaped plain data instead of importing `services/context`. · docs/decisions/runloop.md
139 · The reviewer gets a fresh context, enforced by types. · docs/decisions/runloop.md
140 · The reviewer's tools are read-only. · docs/decisions/runloop.md
141 · The verdict comes back as a `<verdict>{…}</verdict>` block at the end of the final message; the last block wins, and JSON in a code fence inside it is accepted. · docs/decisions/runloop.md
142 · The verdict schema is strict. · docs/decisions/runloop.md
143 · Items the gates checked take the gates' answer, and consistency is checked after merging. · docs/decisions/runloop.md
144 · Invalid output is retried once, with the errors and never the previous output. · docs/decisions/runloop.md
145 · Run outcomes other than `completed` are passed through. · docs/decisions/runloop.md
146 · The reviewer's untrusted input sits in four escaped tag blocks: · docs/decisions/runloop.md
147 · The diff is capped at 150,000 characters. · docs/decisions/runloop.md
148 · Reviewer budget defaults: · docs/decisions/runloop.md
149 · The reviewer's template is `services/context/prompts/reviewer.md.j2`, · docs/decisions/runloop.md
150 · "Done when" parsing stays in `services/tickets/checklist.py`. · docs/decisions/runloop.md
151 · `FakeRunner` accepts a sequence of transcripts · docs/decisions/agents.md
152 · `spool review` runs no gates. · docs/decisions/runloop.md
153 · Note for T13: · docs/decisions/runloop.md
154 · The daemon owns the run loop. · docs/decisions/runloop.md
155 · One run per project · docs/decisions/runloop.md
156 · One worktree per run; retries are new attempts in the same worktree · docs/decisions/runloop.md
157 · SpoolHQ commits, not the agent. · docs/decisions/runloop.md
158 · Files changed come from git · docs/decisions/runloop.md
159 · The state machine · docs/decisions/runloop.md
160 · Retry counters are read from the attempt rows, not kept in memory · docs/decisions/runloop.md
161 · The retry prompt's previous attempt is read from the last finished attempt's files · docs/decisions/runloop.md
162 · Integration is a seam. · docs/decisions/runloop.md
163 · Every step is recorded in the run log · docs/decisions/runloop.md
164 · Run log schema version 2 · docs/decisions/runloop.md
165 · Usage limits pause, never block. · docs/decisions/runloop.md
166 · Other agent outcomes: · docs/decisions/runloop.md
167 · Budget per ticket · docs/decisions/runloop.md
168 · Cancel · docs/decisions/runloop.md
169 · Crash recovery: · docs/decisions/runloop.md
170 · Daemon shutdown leaves runs for recovery. · docs/decisions/runloop.md
171 · `run all` · docs/decisions/runloop.md
172 · Init permission mode `default` is accepted only when it is really safe · docs/decisions/agents.md
173 · Event bus listeners stay cheap: · docs/decisions/runloop.md
174 · `spool run` takes the project as its first argument · docs/decisions/runloop.md
175 · The run endpoints live in `api/routers/runs.py` · docs/decisions/api.md
176 · A project created after the daemon started gets its run log on first use · docs/decisions/runloop.md
177 · The default branch is only ever fast-forwarded; nothing is rebased or merged on it. · docs/decisions/runloop.md
178 · Advancing main is a compare-and-swap. · docs/decisions/runloop.md
179 · A dirty main checkout never blocks the ticket; integration waits. · docs/decisions/runloop.md
180 · Conflicts go back to the implementer once. · docs/decisions/runloop.md
181 · The gates rerun only when the merge-in brought something, with T13's gate-retry rules. · docs/decisions/runloop.md
182 · The squash commit is built on a detached `HEAD` in the worktree. · docs/decisions/runloop.md
183 · Commit message. · docs/decisions/runloop.md
184 · `PROGRESS.md` is updated in the squash commit. · docs/decisions/runloop.md
185 · Each merged ticket gets a lightweight tag `ticket/<id>`. · docs/decisions/runloop.md
186 · The diff guard runs on the staged squash (`git diff --cached --name-only <main_sha>`), case-insensitively. · docs/decisions/runloop.md
187 · The integration journal is schema version 3, not 2. · docs/decisions/runloop.md
188 · Startup recovery of the journal runs after the run log's recovery and before T08's worktree recovery. · docs/decisions/runloop.md
189 · The integrator closes the run itself. · docs/decisions/runloop.md
190 · `spool run integrate <project> <ticket>` · docs/decisions/runloop.md
191 · Hold mode is `run.integration: hold` in `project.yaml` · docs/decisions/runloop.md
192 · T10's retry note is split into `user_note` and `system_note` · docs/decisions/runloop.md
193 · The event kind is `integrate` · docs/decisions/runloop.md
194 · A git error mid-squash restores the worktree. · docs/decisions/runloop.md
195 · The implementer may not run the project's `install` command · docs/decisions/agents.md
196 · The diff guard also drops `.pnpm-store/`, `.npm/` and `.yarn/cache/` · docs/decisions/runloop.md
197 · An added or changed symlink whose target is absolute (POSIX or Windows) or leaves the repo blocks the ticket · docs/decisions/runloop.md
198 · The reviewer judges only the committed diff. · docs/decisions/runloop.md
199 · SpoolHQ's own `.gitignore` ignores `.pnpm-store/`. · docs/decisions/core.md
200 · `spool run status` takes the last merged ticket from the integration journal · docs/decisions/runloop.md
201 · Agents started by SpoolHQ don't edit `PROGRESS.md`. · docs/decisions/runloop.md
202 · The per-ticket token budget counts weighted tokens · docs/decisions/agents.md
203 · The implementer prompt asks for fewer, larger turns · docs/decisions/runloop.md
204 · The prompt takes only the newest history · docs/decisions/runloop.md
205 · `npm_config_verify_deps_before_run=false` is in `ENV_SET`. · docs/decisions/agents.md
206 · The planner is read-only · docs/decisions/projects-tickets.md
207 · Planner inputs: · docs/decisions/projects-tickets.md
208 · Planning rules: · docs/decisions/projects-tickets.md
209 · The planner ends with one `<plan>` JSON block, validated in code: · docs/decisions/projects-tickets.md
210 · "New ids continue from the highest existing number" means: · docs/decisions/projects-tickets.md
211 · Missing test-command item is appended, not refused. · docs/decisions/projects-tickets.md
212 · Draft files: · docs/decisions/projects-tickets.md
213 · Edit detection by hash: · docs/decisions/projects-tickets.md
214 · All-or-nothing writes: · docs/decisions/projects-tickets.md
215 · Invalid ticket files stop the planner · docs/decisions/projects-tickets.md
216 · `spool plan generate|show|approve` run locally · docs/decisions/projects-tickets.md
217 · Plan runs in the run log: · docs/decisions/projects-tickets.md
218 · The API runs the planner in `PlanJobs` · docs/decisions/projects-tickets.md
219 · The planner's budget is `agents.budget_per_ticket.tokens` over both attempts together · docs/decisions/projects-tickets.md
220 · The dashboard plan fixture uses 1.5 h for T01 and T02 · docs/decisions/projects-tickets.md
221 · Copier is the template engine · docs/decisions/projects-tickets.md
222 · Templates get no trust. · docs/decisions/projects-tickets.md
223 · The contract is `spoolhq-template.yaml` · docs/decisions/projects-tickets.md
224 · Sources: · docs/decisions/projects-tickets.md
225 · `spool init --template` refuses anything but a missing or empty `--repo` · docs/decisions/projects-tickets.md
226 · `project.yaml`'s `template` is now a block · docs/decisions/projects-tickets.md
227 · `services.templates` may import `services.projects`, `services.gates` and `services.git`. · docs/decisions/projects-tickets.md
228 · The contract check · docs/decisions/projects-tickets.md
229 · `fastapi-react` pins (2026-10-25): · docs/decisions/projects-tickets.md
230 · `fastapi-react` structure choices: · docs/decisions/projects-tickets.md
231 · The built-in template is excluded from SpoolHQ's ruff and mypy · docs/decisions/projects-tickets.md
232 · `fastapi-react`'s justfile exports `PYTHONUTF8=1`. · docs/decisions/projects-tickets.md
233 · SpoolHQ clones git-URL templates and hands Copier a plain folder (supersedes the clone part of 221–231). · docs/decisions/projects-tickets.md
234 · The `fastapi-react` template uses `httpx` 0.28.1 again, not `httpx2` (supersedes the `httpx2` pin in 229). · docs/decisions/projects-tickets.md
235 · GitHub delivery is chosen per project and per ticket (T17). · docs/decisions/git-github.md
236 · Git auth is the user's own git setup; SpoolHQ fetches by URL. · docs/decisions/git-github.md
237 · Push before local main moves. · docs/decisions/git-github.md
238 · A failed fetch blocks; recovery that can't fetch waits. · docs/decisions/git-github.md
239 · The GitHub token: environment, then the OS keychain (T17). · docs/decisions/git-github.md
240 · Pull request text is escaped, not sanitised. · docs/decisions/git-github.md
241 · The run stores its pull request's number, URL and branch (schema 6). · docs/decisions/git-github.md
242 · Changes requested continue the same run. · docs/decisions/git-github.md
243 · Polling runs in the daemon process, and in its own module. · docs/decisions/git-github.md
244 · What a merged PR does to local main. · docs/decisions/git-github.md
245 · Failures around a pull request. · docs/decisions/git-github.md
246 · A local template folder that is a git repository is cloned like a git URL (T18 step 0; closes the follow-up in 233). · docs/decisions/projects-tickets.md
247 · Remote git calls run ssh in batch mode. · docs/decisions/git-github.md
248 · The merge policy is pure and records every hit (T18). · docs/decisions/runloop.md
249 · The policy runs on the staged squash, before the commit and before the `PROGRESS.md` entry. · docs/decisions/runloop.md
250 · A `needs_human` verdict is integrated like an approval and the policy sends it to a person. · docs/decisions/runloop.md
251 · Hold mode is a policy rule (`hold_mode`), not a separate integrator. · docs/decisions/runloop.md
252 · Approval is recorded per attempt, in the run log. · docs/decisions/runloop.md
253 · Reject reuses `pr_changes`. · docs/decisions/runloop.md
254 · The run row stores the latest decision as JSON (`runs.policy`, schema 7), written with its `policy.decision` event in one transaction · docs/decisions/runloop.md
255 · `merge_policy` settings follow the ticket, not T04's placeholder. · docs/decisions/runloop.md
256 · PR-mode token check moved after the squash. · docs/decisions/runloop.md
257 · Roles resolve through a backend registry · docs/decisions/agents.md
258 · `services/projects` imports `services/agents` · docs/decisions/agents.md
259 · Custom endpoints: `agents.backends.<name>.base_url` and `.model` · docs/decisions/agents.md
260 · One contract suite over adapter cases · docs/decisions/agents.md
261 · A custom endpoint gets SpoolHQ's own token, never the subscription login · docs/decisions/agents.md
262 · Codex CLI is the `codex-cli` backend, on the T09 contract · docs/decisions/agents.md
263 · The policy goes in a per-run permission profile, not `--sandbox` · docs/decisions/agents.md
264 · How Codex enforces each part · docs/decisions/agents.md
265 · No per-command allowlist in Codex; its sandbox stands in for the implementer · docs/decisions/agents.md
266 · Refuse, per role, what Codex can't enforce here · docs/decisions/agents.md
267 · Per-run settings without a per-run `CODEX_HOME` · docs/decisions/agents.md
268 · Codex's environment · docs/decisions/agents.md
269 · Codex's custom endpoint · docs/decisions/agents.md
270 · Codex usage, limits and denials · docs/decisions/agents.md
271 · One process session for both CLIs · docs/decisions/agents.md
272 · Terms check: unclear · docs/decisions/agents.md
273 · Warn, don't refuse, for a Codex reviewer or planner · docs/decisions/agents.md
274 · Real Codex 0.166.0 findings · docs/decisions/agents.md
275 · Refuse Codex in a worktree under a shared temp folder · docs/decisions/agents.md
276 · Plan: Gemini dropped, T31 is the Agent SDK only · docs/decisions/agents.md
277 · The Claude Agent SDK is the `claude-agent-sdk` backend, on the T09 contract · docs/decisions/agents.md
278 · SpoolHQ gives the SDK its own `Transport` · docs/decisions/agents.md
279 · API key only, never a subscription login · docs/decisions/agents.md
280 · The policy per role, twice: Claude Code's options and a `PreToolUse` hook · docs/decisions/agents.md
281 · Cost, the USD budget and billing errors · docs/decisions/agents.md
282 · Testing the SDK backend with the real SDK client and a fake CLI · docs/decisions/agents.md
283 · Starlette's `TestClient` answers with `httpx2` once it is installed · docs/decisions/core.md
284 · Plan: the code graph ticket is T28 · docs/decisions/codegraph.md
285 · The flaky Agent SDK run-loop test was a fixture race, fixed in the fixture · docs/decisions/agents.md
286 · What Graphify 0.9.92 offers, checked rather than remembered · docs/decisions/codegraph.md
287 · The code graph: optional, offline, one cache per project · docs/decisions/codegraph.md
288 · When the map is built · docs/decisions/codegraph.md
289 · The code map in the prompt · docs/decisions/codegraph.md
290 · SpoolHQ never commits a graph · docs/decisions/codegraph.md
291 · A line the Agent SDK can't parse is skipped, not fatal · docs/decisions/agents.md
292 · Tracked files in build folders are committed · docs/decisions/codegraph.md
293 · The Windows subprocess environment was already complete · docs/decisions/agents.md
294 · `spool prompt show` says the map is missing · docs/decisions/codegraph.md
295 · Route inventory and renames · docs/decisions/api.md
296 · One error format, with stable codes · docs/decisions/api.md
297 · ETags: a per-project in-process lock, not an OS file lock · docs/decisions/api.md
298 · Unblock continues the blocked run · docs/decisions/api.md
299 · Paging by `(started_at, id)` · docs/decisions/api.md
300 · The WebSocket checks the token itself · docs/decisions/api.md
301 · How events reach a socket, and the threading rule · docs/decisions/api.md
302 · Closing with 1001 on shutdown · docs/decisions/api.md
303 · The TypeScript client goes through Rust, and the WebSocket token comes from the caller · docs/decisions/api.md
304 · The generated files · docs/decisions/api.md
305 · Secrets · docs/decisions/api.md
306 · Plan: T20 split into T20 and T32 · docs/decisions/desktop.md
307 · Events go through Rust, so the CSP is unchanged · docs/decisions/desktop.md
308 · The Rust WebSocket crate · docs/decisions/desktop.md
309 · The folder picker is Tauri's dialog plugin · docs/decisions/desktop.md
310 · Run events invalidate queries, coalesced · docs/decisions/desktop.md
311 · Trying a stack command is project-scoped, after creation · docs/decisions/api.md
312 · Home's states · docs/decisions/desktop.md
313 · Subscribing from the latest event · docs/decisions/desktop.md
314 · The frontend file-length limit already existed · docs/decisions/core.md
315 · The daemon says what can run · docs/decisions/api.md
316 · Panel state and the tab it opens on · docs/decisions/desktop.md
317 · Disabled controls carry their reason · docs/decisions/desktop.md
318 · Spec autosave · docs/decisions/desktop.md
319 · Generate plan, Re-plan and failures · docs/decisions/desktop.md
320 · Markdown renderer · docs/decisions/desktop.md
321 · Settings · docs/decisions/desktop.md
322 · The daemon ships a WebSocket library · docs/decisions/api.md
323 · An invalid `project.yaml` is reported, not raised · docs/decisions/api.md
324 · Usage, last activity and the run's step come from the run log · docs/decisions/runloop.md
325 · "No spec yet" means blank or untouched · docs/decisions/projects-tickets.md
326 · Project status, most urgent first · docs/decisions/desktop.md
327 · Disabled controls look disabled, with a CSS-only tooltip · docs/decisions/desktop.md
328 · Home and Needs you · docs/decisions/desktop.md
329 · Where the spec won over the PNGs · docs/decisions/desktop.md
330 · Agent docs are split: an index plus area files · docs/decisions/core.md
331 · The context pack expands a decisions index · docs/decisions/runloop.md
332 · Settings opens from anywhere, and "set up an agent" links to it · docs/decisions/desktop.md
333 · Settings layout and secret tests · docs/decisions/desktop.md
334 · Where the spec won over the D2 PNG · docs/decisions/desktop.md
335 · Testing a secret · docs/decisions/api.md
336 · `PLW1514` is on, and `just lint` checks `scripts/` · docs/decisions/core.md
337 · Project creation is a job that rolls back only what it created · docs/decisions/projects-tickets.md
338 · A new project's repo path is untrusted · docs/decisions/api.md
339 · Merge presets map onto the current `merge_policy` keys · docs/decisions/runloop.md
340 · The app polls a creation job · docs/decisions/api.md
341 · Stack commands are optional; without `test`, nothing plans or runs · docs/decisions/projects-tickets.md
342 · `spool init` runs the creation job, with built-in templates only · docs/decisions/projects-tickets.md
343 · Templates have a one-line `summary` · docs/decisions/projects-tickets.md
344 · The old New project dialog stays until T36 · docs/decisions/desktop.md
345 · `spool init` takes folder and git URL templates again; the API doesn't · docs/decisions/projects-tickets.md
346 · A project being created reports `creating`, and nothing else is read · docs/decisions/api.md
347 · The template list carries its commands, and the commands step its progress · docs/decisions/api.md
348 · The New project dialog · docs/decisions/desktop.md
349 · Where the spec won over the D1 PNG · docs/decisions/desktop.md
350 · A rollback that left paths behind is a list entry, `cleanup_failed` · docs/decisions/api.md
351 · The panel while a project is created, and error toasts · docs/decisions/desktop.md
352 · The plan summary is `GET …/plan`, and approve answers 409 `plan_invalid` · docs/decisions/api.md
353 · Listed tickets carry their run activity · docs/decisions/api.md
354 · The Tickets tab · docs/decisions/desktop.md
355 · The read-only ticket drawer · docs/decisions/desktop.md
356 · Where the spec won over the V2 and D4 PNGs · docs/decisions/desktop.md
357 · GitHub-style markdown · docs/decisions/desktop.md
358 · Rust files are under the 500-line limit, and Clippy denies long functions · docs/decisions/core.md
359 · The drawer reuses the existing ticket routes · docs/decisions/api.md
360 · The ticket detail carries the run, attempts and git · docs/decisions/api.md
361 · Unblock resets the retries with a log event · docs/decisions/runloop.md
362 · Ticket edits lock while a run owns the ticket, and refuse only what they introduce · docs/decisions/projects-tickets.md
363 · "Checked 20 s ago" is the poller's memory · docs/decisions/git-github.md
364 · Links are copied, not opened · docs/decisions/desktop.md
365 · The drawer's actions and edit mode · docs/decisions/desktop.md
366 · Where the spec won over the V2 and D3 PNGs · docs/decisions/desktop.md
367 · Tool results and edit line counts are agent events · docs/decisions/agents.md
368 · The implementer's transcript and the steps are run events · docs/decisions/runloop.md
369 · A run's events by attempt window, paged by seq · docs/decisions/api.md
370 · The Run tab's live events · docs/decisions/desktop.md
371 · Where the spec won over the V2 · Run tab, live PNG · docs/decisions/desktop.md
372 · A dev-only fake runner, `SPOOLHQ_DEV_FAKE_RUNNER` · docs/decisions/agents.md
373 · An attempt's reports are typed views over the stored files · docs/decisions/api.md
374 · Each gate starting is a `step` event with the gates done so far · docs/decisions/runloop.md
375 · The Run tab's Gates, Review and Diff panels · docs/decisions/desktop.md
376 · Where the spec won over the V2 PNGs · docs/decisions/desktop.md
377 · The run list carries the table's sums, and the events route its total · docs/decisions/api.md
378 · Past runs and replay · docs/decisions/desktop.md
379 · Where the spec won over the V2 · Run tab, idle PNG · docs/decisions/desktop.md
380 · A hand-added ticket gets the next number, and is Ready unless a draft plan waits · docs/decisions/projects-tickets.md
381 · `POST …/tickets` takes the form's fields, not `{meta, body}` · docs/decisions/api.md
382 · A ready ticket runs without a spec; the spec is needed only for Generate plan · docs/decisions/runloop.md
383 · Add ticket in the Tickets tab · docs/decisions/desktop.md
384 · The replay names the run and the attempt · docs/decisions/desktop.md
385 · A repo's own agent settings are never loaded, and an agent can't add any · docs/decisions/agents.md
386 · Every hook-firing git call goes through `run_git`, and a test enforces it · docs/decisions/git-github.md
387 · An existing repo's commands are checked in a temporary worktree of `HEAD` · docs/decisions/projects-tickets.md
388 · `POST /api/repos/inspect` detects commands from one file, first match wins · docs/decisions/projects-tickets.md
389 · Missing notes files are created at a merge; existing ones keep their bytes · docs/decisions/projects-tickets.md
390 · A push refused by branch protection gets a fixed message · docs/decisions/git-github.md
391 · The New project dialog inspects a picked repo and pre-fills from it · docs/decisions/desktop.md
392 · Ticket ids count the repo's tags and the run log, under an OS lock the CLI and the daemon share · docs/decisions/projects-tickets.md
393 · Run next's spec reason comes from `has_spec` · docs/decisions/desktop.md
394 · The planted-settings check on a conflict retry compares against the main merged in · docs/decisions/runloop.md
395 · CI is four workflows; lint and the Vitest tests run on Linux only · docs/decisions/core.md
396 · CI installs `just` from the `rust-just` wheel on PyPI · docs/decisions/core.md
397 · Daemon tests run in parallel with pytest-xdist · docs/decisions/core.md
398 · The code graph is no longer committed · docs/decisions/codegraph.md
399 · One git call per repository at a time, and a Windows-only config retry · docs/decisions/git-github.md
400 · Drafting tickets is the planner in single-ticket mode, with its own prompt file · docs/decisions/projects-tickets.md
401 · Only an unreadable answer is retried; everything else is a problem on the draft · docs/decisions/projects-tickets.md
402 · Drafts are saved through one path with Add ticket, all files or none · docs/decisions/projects-tickets.md
403 · `spool tickets draft` goes through the daemon · docs/decisions/projects-tickets.md
404 · Draft jobs are read at project routes, not `/api/jobs/{id}` · docs/decisions/api.md
405 · A draft job's usage is a run of kind `draft` · docs/decisions/runloop.md
406 · Every dev fake-runner scenario drafts; `ticket-draft` names it · docs/decisions/agents.md
407 · Drafting in the Add ticket form · docs/decisions/desktop.md
408 · Draft problems the form can't fix don't block · docs/decisions/desktop.md
409 · The implementer's run note is a JSON `<run-note>` block in its final message · docs/decisions/runloop.md
410 · A bad run note or an agent edit of a notes file goes back as a gate retry · docs/decisions/runloop.md
411 · The notes guard diffs from the newest commit on the branch that no attempt made · docs/decisions/runloop.md
412 · The run note's decisions are stored on the run row (schema 8) · docs/decisions/runloop.md
413 · SpoolHQ writes the notes files at merge; agents never do · docs/decisions/projects-tickets.md
414 · The notes check runs before the integration commit and blocks on the first problem · docs/decisions/projects-tickets.md
415 · The final-message summary keeps 16,000 characters · docs/decisions/agents.md
416 · The file-size gate is code the run loop adds after the command gates · docs/decisions/runloop.md
417 · Old flat decisions move as they are, only renumbered `NNN.` · docs/decisions/projects-tickets.md
418 · The template starts split, and its contract check runs the notes check · docs/decisions/projects-tickets.md
419 · SpoolHQ's lint caps PROGRESS.md at 5 recent entries · docs/decisions/core.md
420 · The Settings tab edits a model and base URL per backend · docs/decisions/desktop.md
421 · Keep mine applies the tab's agents onto the disk version · docs/decisions/desktop.md
422 · The Settings tab isn't kept mounted; leaving it with changes asks · docs/decisions/desktop.md
423 · A project card's menu is a `<details>` beside its link · docs/decisions/desktop.md
424 · A project.yaml 422 names its first problem's field · docs/decisions/api.md
425 · A role can carry its own model; base URL stays per backend · docs/decisions/agents.md
426 · The test guard and secret scan are code gates on the ticket's diff, after the file-size gate · docs/decisions/runloop.md
427 · A found secret is reported by path, line and pattern name only · docs/decisions/runloop.md
428 · Main's coverage total is a workspace file written at each merge from the landed gates.json · docs/decisions/runloop.md
429 · New dependencies are a merge-policy rule, read from manifests with the standard library · docs/decisions/runloop.md
430 · The template names its coverage report in its contract · docs/decisions/projects-tickets.md
431 · Model names may contain `@` · docs/decisions/agents.md
432 · Sync finds changes by comparing tickets and runs with what it last queued, not by hooks in each writer · docs/decisions/tracker.md
433 · The outbox is three tables in state.db (schema 9); only run comments and PR links are keyed · docs/decisions/tracker.md
434 · One sync thread serves every project and starts once a project has a tracker block · docs/decisions/tracker.md
435 · Crash recovery adopts a task by its name prefix; the list is read once per adapter · docs/decisions/tracker.md
436 · A tracker.failed event goes on the ticket's latest run · docs/decisions/tracker.md
437 · A rate limit pauses the project's sync and isn't a failure · docs/decisions/tracker.md
438 · The dry run is local and asks no tracker · docs/decisions/tracker.md
439 · ClickUp API v2 checked on 2026-11-21: `markdown_content`, `notify_all` required · docs/decisions/tracker.md
440 · Run comments are built from the run log only · docs/decisions/tracker.md
441 · `tracker.status_map` has one field per ticket status, each with its default · docs/decisions/projects-tickets.md
442 · `GET …/tracker` reads `off` without a tracker block; push answers 409 · docs/decisions/api.md
443 · Stored run data is redacted with the secret scan's patterns, on write · docs/decisions/runloop.md
444 · A value only the high-entropy rule flags is redacted from its attempt after the scan, the one exception to append-only events · docs/decisions/runloop.md
445 · A missing coverage report fails the test guard once main has a total · docs/decisions/runloop.md
446 · Retry re-queues the failed actions with their failures reset; nothing failed is a no-op · docs/decisions/tracker.md
447 · The sync thread also starts on a settings save or a state read with a tracker block · docs/decisions/tracker.md
448 · When the sync failed is a column of `tracker_sync` (schema 10) · docs/decisions/tracker.md
449 · Tracker sync state is polled every 15 s, the one polling exception · docs/decisions/desktop.md
450 · The daemon is packaged with PyInstaller as one file named `spoolhq-<target triple>` · docs/decisions/core.md
451 · The dev-tools check reads the built binary · docs/decisions/core.md
452 · The Rust job builds against an empty sidecar placeholder · docs/decisions/core.md
453 · The app starts its daemon with `std::process`, not the shell plugin · docs/decisions/desktop.md
454 · `/api/health` says `"service": "spoolhq"`; any other answer means the port is taken · docs/decisions/desktop.md
455 · A daemon the app started gets SIGTERM, then a kill after 5 s, when the app exits · docs/decisions/desktop.md
456 · The daemon appends known install folders to `PATH`; it never runs the user's shell · docs/decisions/agents.md
457 · Closing the window hides it while `desktop.keep_running` is on · docs/decisions/desktop.md
458 · Quit shuts an app-started daemon down over `POST /api/shutdown`, with a kill after 15 s · docs/decisions/desktop.md
459 · The launcher runs in its own process group (Unix) or a kill-on-close Job Object (Windows) · docs/decisions/desktop.md
460 · The quit confirm and the tray status are native and come from Rust · docs/decisions/desktop.md
461 · Settings → General has Quit SpoolHQ, the one new webview permission · docs/decisions/desktop.md
462 · `config.toml` is edited line by line, and refused when that isn't safe · docs/decisions/core.md
463 · Installers: AppImage, `.deb` and `.rpm`; NSIS; a `.dmg` for macOS arm64 and x86_64 · docs/decisions/desktop.md
464 · The updater plugin is registered in Rust only, with `requireSignedVersion` on · docs/decisions/desktop.md
465 · The macOS app is ad-hoc signed · docs/decisions/desktop.md
466 · Linux updates go through the AppImage only · docs/decisions/desktop.md
467 · One app version in three files, set by `just set-version` · docs/decisions/core.md
468 · `latest.json` is built by `scripts/release.py`, not `tauri-action` · docs/decisions/core.md
469 · The update check runs in Rust; the webview gets two app commands, no updater permission · docs/decisions/desktop.md
470 · Install and restart: verify, ask the daemon, shut down, install · docs/decisions/desktop.md
471 · `.deb` and `.rpm` installs are told apart by `APPIMAGE` · docs/decisions/desktop.md
472 · The dev feed override is debug-only and local-only; the key never changes · docs/decisions/desktop.md
473 · Linux builds on `ubuntu-22.04`, checked for glibc 2.35 · docs/decisions/desktop.md
474 · A release tag must be annotated with a message · docs/decisions/desktop.md
475 · `PUT /api/settings/desktop` writes only the keys sent · docs/decisions/desktop.md
476 · The app installs rustls's ring provider at launch · docs/decisions/desktop.md
477 · The release builds start the real app and check its daemon · docs/decisions/core.md
478 · Benchmarks live outside SpoolHQ's repo; only a generic scorer is inside · docs/decisions/core.md
479 · Gate excerpts keep every diagnostic first, with 25% slack · docs/decisions/runloop.md
480 · The block reason names every failing gate, in run order · docs/decisions/runloop.md
481 · Each attempt keeps the prompt it was sent, with its SHA-256 (schema 11) · docs/decisions/runloop.md
482 · The renderer's gate-excerpt cap is a backstop at 10,500 characters · docs/decisions/runloop.md
483 · The implementer's commands get offline uv settings and one writable per-run cache folder · docs/decisions/agents.md
484 · Install runs before the first implement, outside the sandbox; a failure blocks · docs/decisions/runloop.md
485 · A stamp in the worktree's git folder decides whether install is skipped · docs/decisions/runloop.md
486 · Every backend must pass the command contract · docs/decisions/agents.md
487 · All of an attempt's gate excerpts together are capped at 21,000 characters · docs/decisions/runloop.md
488 · A gate failure never makes the next prompt fail to build · docs/decisions/runloop.md
489 · A matching prompt hash doesn't prove what the agent was told · docs/decisions/runloop.md
490 · The 1,000-character floor is per gate · docs/decisions/runloop.md
491 · A shrunk excerpt says it was shrunk, and its new cut markers count excerpt lines · docs/decisions/runloop.md
492 · CI tries the `just` install three times · docs/decisions/core.md
493 · A ticket declares the test files it may delete in `allow_deletions`, as anchored globs · docs/decisions/projects-tickets.md
494 · The test guard lets through only deleted test files an `allow_deletions` glob matches · docs/decisions/runloop.md
495 · The install stamp includes a hash of the tracked lockfiles · docs/decisions/runloop.md
496 · A draft whose `allow_deletions` has a problem can't be saved; its globs are never dropped · docs/decisions/projects-tickets.md
497 · A draft's bad phase is still left out with a note; only globs block · docs/decisions/projects-tickets.md
498 · The test guard counts a kept Python file's tests and skip markers with `ast` · docs/decisions/runloop.md
499 · JS/TS test files keep the textual marker check; it is a heuristic · docs/decisions/runloop.md
500 · Plan.md is an index; each ticket is its own file under `docs/plan/` · docs/decisions/core.md
501 · No ticket file is exempt from the scope-bullets check · docs/decisions/core.md
502 · `allow_deletions` is the only route past the test guard; a "Done when" item never exempts · docs/decisions/runloop.md
503 · A blocked removal that `Done when` names says it looks intended and points at `allow_deletions` · docs/decisions/runloop.md
504 · A draft's `allow_deletions` is edited in its form, each glob checked as it is typed · docs/decisions/desktop.md
505 · A not-ready attempt artifact is never cached; a written one is cached forever · docs/decisions/desktop.md
506 · One `shared/glob-cases.json` pins the `allow_deletions` glob rules for both copies · docs/decisions/core.md
507 · A ticket's full progress note lives in its plan file; PROGRESS.md keeps five short entries and no archive · docs/decisions/core.md
508 · check_plan.py owns the PROGRESS.md rules; check_decisions.py is for decisions only · docs/decisions/core.md
509 · SpoolHQ's own repo and the projects it generates use different notes layouts, on purpose · docs/decisions/core.md
510 · Managed projects keep each ticket's full note in docs/progress/T<NN>.md and five short entries in PROGRESS.md · docs/decisions/core.md
511 · The run note's summary is required and at most 80 words; a missing or long one is a retry · docs/decisions/core.md
512 · The notes check counts PROGRESS.md entries between the markers and needs each ticket's progress file · docs/decisions/core.md
513 · The notes-layout mismatch T63 opened is closed; recent-plus-archive projects are not converted · docs/decisions/core.md
514 · A client that leaves before its auth message is a disconnect, not a 4401 · docs/decisions/api.md
515 · Every close in the events router goes through `_close`, which tolerates a vanished client · docs/decisions/api.md
516 · The contract check gives `start` a free port as its last argument · docs/decisions/projects-tickets.md
517 · Gates and guards in `run.unattended_allow` fail validation · docs/decisions/runloop.md
518 · The unattended session is stored on the run it is working on (schema 13) · docs/decisions/runloop.md
519 · Unattended ceilings are cumulative per run, re-read at each resume · docs/decisions/runloop.md
520 · The unattended summary reports each ticket's status verbatim · docs/decisions/runloop.md
521 · Unattended mode with `run.integration: hold` warns, once at start and in the summary · docs/decisions/runloop.md
522 · `not_checked` is a fourth gate status that never fails the run and is never shown as a pass · docs/decisions/runloop.md
523 · `format` is a contract command, never a gate · docs/decisions/runloop.md
524 · The Run tab shows `not_checked` as skipped until T39 · docs/decisions/runloop.md
525 · The contract check holds `start` for 5 seconds, then stops its process group · docs/decisions/projects-tickets.md
526 · `Commands.allowed()` leaves out `start` · docs/decisions/projects-tickets.md
527 · Project creation copies `format`, `smoke` and `start` from the template's contract; the checked gates still come from the request · docs/decisions/projects-tickets.md
528 · `unanchored_criteria` detection is deliberately simple and never blocks approval · docs/decisions/projects-tickets.md
529 · Plan warnings are a separate list, not problems with a severity · docs/decisions/projects-tickets.md
530 · The `unanchored_criteria` flag is recomputed at approval · docs/decisions/projects-tickets.md
531 · Test literals are evidence only for projects without a template · docs/decisions/projects-tickets.md
532 · `unanchored_criteria` fires only on a non-empty inventory and a term the ticket names · docs/decisions/projects-tickets.md
533 · Backtick and bold spans count as values; a ticket id never does · docs/decisions/projects-tickets.md
534 · `unanchored_criteria` means neither a literal nor a stated reason, and applies only to tickets with a `needs_examples` key · docs/decisions/projects-tickets.md
535 · A hand-written ticket inside a generated plan is exempt until it gets the key · docs/decisions/projects-tickets.md
536 · Only the sample-data part of the evidence inventory is cached · docs/decisions/projects-tickets.md
537 · Unattended mode grants `diff_size` but never `hold_mode` · docs/decisions/runloop.md
538 · In unattended mode a rule not granted holds the ticket in `awaiting_approval` · docs/decisions/runloop.md
539 · `secret_scan`, `test_guard` and `repo_safety` are accepted in `run.unattended_allow` and grant nothing · docs/decisions/runloop.md
540 · The unattended grant also applies with a GitHub remote · docs/decisions/runloop.md
541 · Unattended budgets and the summary apply only to an unattended `run all` · docs/decisions/runloop.md
542 · The unattended session lives in daemon memory · docs/decisions/runloop.md
543 · The Unattended section shares the Settings tab's one Save · docs/decisions/desktop.md
544 · The waivable rules are a list in the app, checked against the daemon's by a test · docs/decisions/desktop.md
545 · Home's unattended badge comes from `ProjectSummary.unattended` · docs/decisions/desktop.md
546 · A test patches names in the module under test, never a shared module through it · docs/decisions/core.md
547 · The test helper `alive()` reads only `/proc` on Linux, and a vanished entry means gone · docs/decisions/core.md
548 · A test that needs a taken port holds an ephemeral one · docs/decisions/core.md
549 · `scripts/check_test_patches.py` fails lint when a test patches a standard-library module · docs/decisions/core.md
550 · Claude Code always gets an explicit `--model`; with none configured the attempt refuses to start · docs/decisions/agents.md
551 · A rejected `rate_limit_event` with an `errorCode` is a configuration error, not a usage limit · docs/decisions/agents.md
552 · A usage limit needs a positive signal, and keeps its exit code and stderr · docs/decisions/agents.md
553 · `--max-turns` is not in `claude --help` on 2.1.336, but still accepted; watch it · docs/decisions/agents.md
554 · A usage limit resetting more than `limits.max_usage_pause_h` away blocks the ticket · docs/decisions/runloop.md
555 · Every adapter names its model; with none configured the attempt refuses to start · docs/decisions/agents.md
556 · Only known entitlement `errorCode`s make a rejected `rate_limit_event` a configuration error; an unknown code is still a usage limit, and is logged · docs/decisions/agents.md
557 · The live Claude test checks what was denied, not how many times · docs/decisions/agents.md
558 · The real Codex tests take their model from `SPOOLHQ_CODEX_MODEL` and skip without it · docs/decisions/agents.md
559 · A contract test's timeout bound leaves a slow runner time to start the fake CLI and act · docs/decisions/core.md
560 · `just ci-wait` is the one way to wait for CI · docs/decisions/core.md
561 · Model suggestions are hints, never a whitelist; a custom endpoint's come live from its models route · docs/decisions/agents.md
562 · Codex and Claude's suggestions are a versioned `catalog/models.json` shipped in the package · docs/decisions/agents.md
563 · The model test runs one turn in a throwaway git folder under the SpoolHQ home, and returns only a fixed message and the model reported · docs/decisions/agents.md
564 · Codex does not report the model it used, so the test says so instead of echoing the request · docs/decisions/agents.md
565 · The model routes take the form's backend, model and base URL, saved or not · docs/decisions/agents.md
566 · A role's model is an `Input` with a native `<datalist>`, and an empty effective model is a standing problem, not an alert · docs/decisions/desktop.md
567 · CLAUDE.md says to wait for CI with `just ci-wait` · docs/decisions/core.md
568 · The shipped model list holds only names that passed the model Test; Codex's is cut to two · docs/decisions/agents.md
569 · `models.json` records how each shipped name was verified · docs/decisions/agents.md
570 · Live model suggestions wait 500 ms for the base URL to settle, and abort the request they leave behind · docs/decisions/desktop.md
571 · Codex's suggestions come from Codex itself, per login; none are shipped for it · docs/decisions/agents.md
572 · Codex refusing a model for the account is a configuration error, like `credits_required` · docs/decisions/agents.md
573 · A live model list says where it came from: the endpoint, or the CLI for this login · docs/decisions/desktop.md
574 · Acceptance cases are one YAML file per ticket, each case naming its "Done when" item · docs/decisions/runloop.md
575 · The authoring pass runs only for planner-generated tickets, at their first start, in the run's worker when it needs an agent · docs/decisions/runloop.md
576 · SpoolHQ's own commits to main are made in a throwaway detached worktree and fast-forwarded with `advance` · docs/decisions/git-github.md
577 · An item no case covers is inexpressible; an inexpressible ticket waits in `awaiting_approval`, and approving it puts it back to `ready` · docs/decisions/runloop.md
578 · The acceptance guard refuses any change under `gates.acceptance_dir` since the merge base · docs/decisions/runloop.md
579 · The acceptance gate runs after smoke, is skipped when install or smoke failed, and is `not_checked` without cases · docs/decisions/runloop.md
580 · The acceptance runner stops its own process tree: a POSIX session, a Windows Job Object joined before the process runs · docs/decisions/runloop.md
581 · The runner checks its port is released by connecting, not by binding · docs/decisions/runloop.md
582 · A command case may only run what the implementer may run · docs/decisions/runloop.md
583 · The ticket list's case counts read the main checkout's files · docs/decisions/api.md
584 · The port-8000 test holds 8000 when it is free and accepts it already held · docs/decisions/core.md
585 · An item the authoring pass declines is recorded in the case file and reported `not_checked`; only a failed pass holds the ticket · docs/decisions/runloop.md
586 · Cases are written at plan approval, in a background `plan` run; a ticket's first run writes them only if approval didn't · docs/decisions/runloop.md
587 · A file SpoolHQ writes ends its header with the hash of the rest; re-authoring replaces a file only while it matches · docs/decisions/runloop.md
588 · Approval's pass and a starting run serialize per ticket on an in-process lock, and re-check the file under it · docs/decisions/runloop.md
589 · A multi-step HTTP case is `before` requests followed by the case's own request; only `{{stepN.id}}` substitutes · docs/decisions/runloop.md
590 · The drawer lists the items no acceptance case checks, with why · docs/decisions/desktop.md
591 · `spool plan approve` writes acceptance cases too, through the daemon's selection and `author_plan`, in the foreground · docs/decisions/runloop.md
592 · A partly checked ticket's acceptance gate names what it didn't check, in its command and its excerpt, whatever the outcome · docs/decisions/runloop.md
593 · A ticket's interface is an `## Interface` section of its body, not a frontmatter key · docs/decisions/projects-tickets.md
594 · `undeclared_interface` is a missing declaration, not detected external behaviour; leaving `interface` out is a warning, not a retry · docs/decisions/projects-tickets.md
595 · The authoring pass asserts a declared interface even though the repository lacks it · docs/decisions/runloop.md
596 · The plan banner lists undeclared interfaces apart from unanchored criteria · docs/decisions/desktop.md
597 · A case may not write an integer id the ticket doesn't fix · docs/decisions/runloop.md
598 · `{{stepN.id}}` reads the same quoted or unquoted · docs/decisions/runloop.md
599 · A command the ticket's `## Interface` declares may be a case · docs/decisions/runloop.md
600 · The authoring pass is told the sample data's folder and file names as identifiers · docs/decisions/runloop.md
601 · Ticket bodies are parsed through `Ticket.text`, with `\n` line endings; `body` stays byte for byte · docs/decisions/projects-tickets.md
602 · A declared command is a case only token for token, and only without a placeholder · docs/decisions/runloop.md
603 · A case may not read `{{stepN.id}}` from a step whose declared route returns a list · docs/decisions/runloop.md
604 · An expected `json` list holds at most three items unless the ticket states its length · docs/decisions/runloop.md
605 · A literal id counts as fixed only in a path or right after the word `id` · docs/decisions/runloop.md
606 · A custom endpoint's `wire_api` defaults to `responses`, not `chat` · docs/decisions/agents.md
607 · Endpoints live in `<home>/endpoints.yaml`, not `config.toml` · docs/decisions/agents.md
608 · An endpoint's base URL is refused at the door if it could break out of a TOML value · docs/decisions/agents.md
609 · An endpoint's key is in the keychain as `endpoint-key:<name>`, write-only · docs/decisions/agents.md
610 · Test probes the form's values; the result is kept only on the saved endpoint it describes · docs/decisions/agents.md
611 · The probe timeout is 3 s; the 15 s constants are left alone · docs/decisions/agents.md
612 · A role stores only an endpoint's name and model; its context window is kept per model on the endpoint · docs/decisions/agents.md
613 · A role's endpoint is resolved when a run starts, and a failure refuses the run; nothing falls back · docs/decisions/agents.md
614 · Every Codex `-c` value from stored or typed text goes through one TOML string helper; the provider id is `spoolhq_<name>` · docs/decisions/agents.md
615 · The run's key comes from `SPOOLHQ_ENDPOINT_KEY_<NAME>`, then the keychain, and reaches only the child's environment · docs/decisions/agents.md
616 · A 404 from the `/responses` route has its own message, in the Calls tools probe · docs/decisions/agents.md
617 · A chat template that refuses a second system message is fixed on the server, not worked around in SpoolHQ · docs/decisions/agents.md
618 · `just test-daemon` runs at most 8 xdist workers · docs/decisions/core.md
619 · A run counts as going only while `active` and its own status agree · docs/decisions/desktop.md
620 · The planner is running only when its run runs and the plan says `planning` · docs/decisions/desktop.md
621 · Reconnecting is left to Rust's replay and to refetching on mount; there is no "reconnected" message · docs/decisions/desktop.md
622 · A failed attempt carries a failure class from a closed list, and every failure in run order · docs/decisions/runloop.md
623 · A formatting failure is repaired by running the declared `format` command once, as no attempt · docs/decisions/runloop.md
624 · Two consecutive retries with the same fingerprint stop the ticket, blocked, for no progress · docs/decisions/runloop.md
625 · A round runs at most 1 + gate_retries + review_retries attempts, conflict retries included · docs/decisions/runloop.md
626 · The retry prompt ends with a short summary of what failed · docs/decisions/runloop.md
627 · A format gate's exit code decides the `format` class; no gate's log is read to classify · docs/decisions/runloop.md
628 · The format gate runs `format_check`, or else `format` and asks git; the change it makes is the repair · docs/decisions/runloop.md
629 · Without `format_check`, `spool gates` and the integration's gate run may reformat files · docs/decisions/runloop.md
630 · On Windows a backslash in a declared command is a path separator, and a program named by a path is looked up where the command runs · docs/decisions/runloop.md
631 · Outside the run loop the format gate never runs `format`; inside it nothing changes · docs/decisions/runloop.md
632 · `fastapi-react` declares `format` (`just format`) and `format_check` (`just format-check`) · docs/decisions/projects-tickets.md
633 · In CI an unlisted skip fails the job, and the template's own tests run in the Template smoke workflow · docs/decisions/core.md
634 · Code computes the review verdict; the reviewer never states one · docs/decisions/runloop.md
635 · A review result needs a changed file as evidence, or code makes it `not_checked` · docs/decisions/runloop.md
636 · Scope findings name changed files; what is always in scope is one function · docs/decisions/runloop.md
637 · Unverifiable items alone block the ticket at once, on its plan · docs/decisions/runloop.md
638 · `needs_human` now only means the reviewer's answer could not be read twice · docs/decisions/runloop.md
639 · The review's diff starts at the merge base with the default branch · docs/decisions/runloop.md
640 · The coverage check fails only below a floor, or past a tolerance below the high-water mark · docs/decisions/runloop.md
641 · The high-water mark is the highest one the merges' `integrate` events record · docs/decisions/runloop.md
642 · `gates.coverage_floor` is new and off by default · docs/decisions/runloop.md
643 · The coverage retry prompt warns against tests written for the number · docs/decisions/runloop.md
644 · The high-water mark is the best of the last `gates.coverage_window` merges, default 5 · docs/decisions/runloop.md
645 · `spool coverage reset` is the one way to lower the mark by hand, and it refuses inside a run · docs/decisions/runloop.md
646 · The coverage retry line states the rule and names no check that would catch a breach · docs/decisions/runloop.md
647 · The coverage window defaults to 3, since the floor, not the window, bounds erosion · docs/decisions/runloop.md
648 · A template may set `gates.coverage_floor`, and `fastapi-react` sets 80 · docs/decisions/projects-tickets.md
649 · A "Done when" item's check is a trailing `<!-- check: X -->` on its line, not a frontmatter key · docs/decisions/projects-tickets.md
650 · The planner's `done_when` items are `{text, check}` objects; a bare string is an item with no check · docs/decisions/projects-tickets.md
651 · A second answer wrong only in its items' checks is written, and each bad item blocks approval as `invalid_check` · docs/decisions/projects-tickets.md
652 · The backstop is a fixed list: `PROGRESS.md`, `DECISIONS.md`, `docs/decisions/`, `run note`, `agent's report` · docs/decisions/projects-tickets.md
653 · An item with no marker is read as `diff`, never blocked, and reported once as `unvalidated_checks` · docs/decisions/projects-tickets.md
654 · The declared gates are read from `project.yaml`; `acceptance`, `test_guard` and `secret_scan` are always declared · docs/decisions/projects-tickets.md
655 · `gate:<name>` items reach the reviewer through T72's `gate_checked`; a named command still wins · docs/decisions/runloop.md
656 · The drawer shows each item's check; rejected items are banner problems; unvalidated items are one banner notice · docs/decisions/desktop.md
657 · Inspect reports `branch_notice`; the dialog offers the origin and never fills the remote with it · docs/decisions/api.md
658 · Pushes go to the literal `git.remote` URL, so `pushurl` and `pushInsteadOf` don't apply; documented, not changed · docs/decisions/git-github.md
659 · The prompt's repo docs come from the worktree, symlink-free and capped at 1 MB, through a reader in `core/` · docs/decisions/runloop.md
660 · A declined acceptance item leaves the gate path: not a pass, not `not_checked`, not a block · docs/decisions/runloop.md
661 · A provider overload is read only from a structured field: Claude Code and the Agent SDK have one, Codex doesn't · docs/decisions/agents.md
662 · A provider overload pauses and resumes by itself after 5, 15 and 45 minutes, then waits for a person; it never blocks · docs/decisions/runloop.md
663 · A paused run shows its own reason, and a timed pause offers Resume now · docs/decisions/desktop.md
664 · An expected `json` value matches by one rule: lists by length and position, objects by the keys they name, scalars by value and type · docs/decisions/runloop.md
665 · Every gate that starts the app gets its own new, empty `SPOOLHQ_DATA_DIR`, outside the worktree, removed afterwards; nothing is reset · docs/decisions/runloop.md
666 · An app that ignores `SPOOLHQ_DATA_DIR` makes the acceptance gate `not_checked`, by a structural check only · docs/decisions/runloop.md
667 · `fastapi-react` puts its database in `SPOOLHQ_DATA_DIR/app.db` when that is set, over `APP_DATABASE_URL` and `.env` · docs/decisions/projects-tickets.md
668 · The Gates panel shows `not_checked` as its own row state, opened to show its reason · docs/decisions/desktop.md
669 · A `before` step may `select` one element of a list response and bind one field as `{{name}}`; nothing more · docs/decisions/runloop.md
670 · A bare `{{stepN.id}}` on a declared list route is now an invalid answer pointing at `select`, not a decline · docs/decisions/runloop.md
671 · The agent edits manifests only; a lockfile in its attempt's own commits is refused as `lockfile_edited` and put back by SpoolHQ · docs/decisions/runloop.md
672 · `commands.lock` is an optional contract command, run only by SpoolHQ outside the sandbox through the exact-match path; `fastapi-react` declares `just lock` · docs/decisions/runloop.md
673 · New dependencies are approved before the lock command runs: the attempt waits `interrupted`, `approve` starts a `lock` attempt, `reject` puts the manifests back · docs/decisions/runloop.md
674 · SpoolHQ's own commits on a ticket's branch are authored `SpoolHQ <spoolhq@localhost>` · docs/decisions/runloop.md
675 · A dependency added or changed in a manifest must name one exact version · docs/decisions/runloop.md
676 · A failing install with a lockfile that differs from main restores it from main, locks again if needed, and retries once, in the install step before any agent · docs/decisions/runloop.md
677 · A failing lock command goes back to the agent as `install` (identifier `lock`), whatever made it fail · docs/decisions/runloop.md
678 · A denial is only what a backend reports in a structured field; Codex reports none, so it produces no denials · docs/decisions/agents.md
679 · The retry prompt lists the commands that failed with their exit code and output; only a structured denial is said to stay denied · docs/decisions/runloop.md
680 · With no network in the agent's sandbox, the implementer isn't offered `smoke` and is told SpoolHQ runs the smoke check · docs/decisions/runloop.md
681 · An attempt shows its failed commands and its genuinely denied ones apart, each as icon and label with the command names · docs/decisions/desktop.md
682 · The lock check compares the branch with the merge base, not the attempt with its own start · docs/decisions/runloop.md
683 · The install stamp hashes the manifests as well as the lockfiles · docs/decisions/runloop.md
684 · A `just` lock command whose recipe is missing blocks the ticket, decided by `just --show`'s exit status · docs/decisions/runloop.md
685 · Rejecting held dependencies puts back only the declined ones; the hold names only those not yet approved · docs/decisions/runloop.md
686 · An item with an acceptance case is gate-checked when the acceptance gate passed, `check:` marker or not, through the one `gate_checked` · docs/decisions/runloop.md
687 · A gate-checked item is a `GateCheck` naming its gate and cases; the review side reads it through a `Protocol` · docs/decisions/runloop.md
688 · The reviewer may read a changed file in full as evidence, must do so before a `not_checked` about it, and judges an absence item from the file · docs/decisions/runloop.md
689 · The `not_checked` block message says what could not be verified and lists the ways forward, without blame · docs/decisions/runloop.md
690 · The reviewer prompt says how to read for its backend: Claude's `Read`, `Glob` and `Grep`, or for Codex read-only shell commands, files read directly and never git · docs/decisions/runloop.md
691 · A Codex `exec` that ran no command shows in the Run tab transcript and in `transcript.jsonl` · docs/decisions/runloop.md
692 · The implementer prompt needs no reading change: its git works, and the T15 run's one failing `git show` named a deleted file · docs/decisions/runloop.md
693 · The planner and ticket-drafting prompts say how to read for their backend too, without the reviewer's git sentence; a missing `shell_reads` means Claude's wording · docs/decisions/runloop.md
694 · On Linux, a writing Codex role's commands get Codex's managed network proxy instead of its seccomp network filter; "no network" now rests on that proxy's deny-all default · docs/decisions/agents.md
695 · Every Codex implementer session starts with an egress check in the sandbox it will get; anything that gets out, or a check that can't run, fails the run · docs/decisions/agents.md
696 · A command that exits above 128 was interrupted by a signal, not failed; its duration is SpoolHQ's own clock, and SpoolHQ runs no command timer · docs/decisions/runloop.md
697 · The retry prompt says an interrupted command did not finish and shows no output; the Run tab and `spool runs show` list it apart · docs/decisions/runloop.md
698 · An item's assertions live in the case file's `items`, and each case's `asserts` counts them from 1 · docs/decisions/runloop.md
699 · An item is gate-checked only when its cases' `asserts` cover every assertion; otherwise it is a reviewer item told what the gate proved · docs/decisions/runloop.md
700 · A case file from before assertions counts as partly covered, and is not rewritten · docs/decisions/runloop.md
701 · An item marked `gate:acceptance` that no case checks goes to the reviewer when the gate passed · docs/decisions/runloop.md
702 · The authoring prompt calls a false claim the worst outcome, and rules out a command's own success message as proof · docs/decisions/runloop.md
703 · A gate's proof lives in the item's `gate_asserts`, counted like `asserts` · docs/decisions/runloop.md
704 · One union decides cover: cases' `asserts` and passed gates' `gate_asserts`; a named command or a `gate:<name>` marker proves nothing by itself · docs/decisions/runloop.md
705 · An item that says only that a configured command passes keeps taking that command's result, with no entry in the case file · docs/decisions/runloop.md
706 · An item in both `gate_asserts` and `declined` is accepted, and declined wins · docs/decisions/runloop.md
707 · The authoring prompt says a passing command proves only that it passed, and a marker is not proof · docs/decisions/runloop.md
708 · The resolver edits the ticket's case file on its branch; the ticket file is never written · docs/decisions/runloop.md
709 · The allowlist checks the change produced, by path and by section · docs/decisions/runloop.md
710 · An item may not lose assertions, and repeating one doesn't count · docs/decisions/runloop.md
711 · An item whose case the resolver edited goes to the reviewer for good, like an item it edited · docs/decisions/runloop.md
712 · The resolver runs in an empty repository, on the planner's backend · docs/decisions/runloop.md
713 · Every answer counts towards `limits.max_resolutions`, over all the ticket's runs; a run without an answer doesn't · docs/decisions/runloop.md
714 · Resolutions are events, with no schema version · docs/decisions/runloop.md
715 · Each resolution is replayed as its own commit under the squash · docs/decisions/runloop.md
716 · `resolver_touched` is a merge-policy rule nothing waives; without a remote it waits for approval · docs/decisions/runloop.md
717 · A resolved item is read and replaced over all its lines; `parse_done_when` still reads the first · docs/decisions/runloop.md
718 · Every reader gets a "Done when" item whole, from `parse_done_when` · docs/decisions/runloop.md
719 · `spool review` judges the words the run loop judges, through `as_judged` · docs/decisions/runloop.md
720 · `resolver_touched` can be allowed per project in `run.unattended_allow`, off by default · docs/decisions/runloop.md
721 · The unattended summary names what the resolver changed and points to the texts · docs/decisions/runloop.md
722 · A pull request with a resolver commit warns against squashing; nothing detects a squash · docs/decisions/runloop.md
723 · The origin is offered with Push to origin, never filled in, and one line by Create says what is pushed where · docs/decisions/desktop.md
724 · A `pushurl` guard applies to pushes by URL, checked in the one function that pushes · docs/decisions/git-github.md
725 · A saved `git.remote` is shown in Settings, never changed · docs/decisions/desktop.md
726 · SpoolHQ's notes live at the root, or together in `docs/spoolhq` when the repo has its own · docs/decisions/projects-tickets.md
727 · The conversion of flat notes is removed · docs/decisions/projects-tickets.md
728 · The notes check never judges files SpoolHQ didn't write · docs/decisions/projects-tickets.md
729 · A refused acceptance case is withdrawn for the run, never edited · docs/decisions/runloop.md
730 · In a file a person edited, only cases no correct work can pass are withdrawn · docs/decisions/runloop.md
731 · An expected response may not hold an empty object `{}` · docs/decisions/runloop.md
732 · The second authoring answer drops refused cases instead of holding the ticket · docs/decisions/runloop.md
733 · The coverage report is evidence for a coverage item, and only for that · docs/decisions/runloop.md
734 · The coverage report is deleted before the gates, so it can't be stale · docs/decisions/runloop.md
735 · Claude Code, Codex and the Claude Agent SDK all stay supported · docs/decisions/agents.md
736 · Every role is checked before a run starts, resumes or is unblocked · docs/decisions/runloop.md
737 · An unavailable backend pauses the run instead of blocking the ticket · docs/decisions/runloop.md
738 · The reviewer and the resolver get the spec, as meaning and not as evidence · docs/decisions/runloop.md
739 · `unverified_items` can be allowed in `run.unattended_allow`, off by default · docs/decisions/runloop.md
740 · Agents never run in a system temp folder · docs/decisions/agents.md
741 · A login check that failed is never reported as "not logged in" · docs/decisions/agents.md
742 · Claude Code's login is looked for in three places: the saved login, `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` · docs/decisions/agents.md
743 · A ticket's history is worked out from the run log, never stored separately · docs/decisions/runloop.md
744 · On Linux every project command of a run goes through bubblewrap, and never falls back · docs/decisions/runloop.md
745 · The sandbox is checked with `true` before every command, and its failure is not a gate failure · docs/decisions/runloop.md
746 · Each project has one gate cache in the user's cache folder, outside the SpoolHQ home · docs/decisions/runloop.md
747 · Credential files are masked with `/dev/null`, and the deny lists live in `core/denied_paths.py` · docs/decisions/runloop.md
748 · The reviewer sees the product around the ticket, and still never the implementer's account · docs/decisions/runloop.md
749 · A product problem counts only when code confirms the files it names · docs/decisions/runloop.md
750 · A product problem goes back with its fix, or on to the open ticket that covers it; no person is asked · docs/decisions/runloop.md
751 · A push to `main` runs CI on Linux only; macOS and Windows run every night and by hand · docs/decisions/core.md
752 · `just ci-wait` waits only for push runs and names the last "Other systems" run; `just ci-others` starts one and waits for it · docs/decisions/core.md
753 · Reference images are part of the policy, for read-only roles only · docs/decisions/agents.md
754 · Reference images are PNG or JPEG only, decided by the first bytes · docs/decisions/agents.md
755 · Reference images are checked twice: when they go on the policy, and again before a run starts anything · docs/decisions/agents.md
756 · One UI spec for the whole plan, and each ticket gets a selection of it · docs/decisions/projects-tickets.md
757 · A screen's route is a field, not part of its heading · docs/decisions/projects-tickets.md
758 · Every status of a screen has its own required fields · docs/decisions/projects-tickets.md
759 · A read-only run of its own writes the UI spec before the planner · docs/decisions/projects-tickets.md
760 · An edited UI spec draft is never overwritten · docs/decisions/projects-tickets.md
761 · Planning stops when the UI spec can't be written · docs/decisions/projects-tickets.md
762 · A model that can't see says so in a field, and its images must have been opened · docs/decisions/projects-tickets.md
763 · The UI spec's warning has its own line in the plan banner · docs/decisions/projects-tickets.md
764 · The shell has a status, like a screen · docs/decisions/projects-tickets.md
765 · What a spec says about existing screens is checked against the tracked files · docs/decisions/projects-tickets.md
766 · A route that isn't found is only a note · docs/decisions/projects-tickets.md
767 · A re-plan lists where the last spec and the code differ, and no screen disappears silently (superseded by 768 and 770) · docs/decisions/projects-tickets.md
768 · The design run never sees what the last spec says about today's app · docs/decisions/projects-tickets.md
769 · Code finds the routes, and each must be accounted for · docs/decisions/projects-tickets.md
770 · Specs are compared by code, by id, and only in their fields · docs/decisions/projects-tickets.md
771 · A lockfile only SpoolHQ committed is never out of scope, decided by recorded hash · docs/decisions/runloop.md
772 · A plan is made beside a ticket run, although only one agent writes code at a time · docs/decisions/projects-tickets.md
773 · New tickets are checked against the current ones under the ticket lock · docs/decisions/projects-tickets.md
774 · The planner's tickets give way when a number was taken · docs/decisions/projects-tickets.md
775 · A mistake in a draft doesn't stop the tickets that are going · docs/decisions/runloop.md
776 · A plan's run is marked, and the app follows that run · docs/decisions/runloop.md
777 · The planning panel sits above the list and shows actions, not a transcript · docs/decisions/desktop.md
778 · Deleting a project keeps its repository unless the user asks for it too · docs/decisions/projects-tickets.md
779 · A repository's folder is deleted only when it is provably the project's alone · docs/decisions/projects-tickets.md
780 · Sessions don't wait for CI; they start with `just ci-last` · docs/decisions/core.md
781 · What an earlier review asked for is in the ticket's scope, decided by the stored files · docs/decisions/runloop.md
782 · A product problem sent back is never "no progress" · docs/decisions/runloop.md
783 · The resolver may continue a ticket on which only product problems and scope findings are open · docs/decisions/runloop.md
784 · The planner's backend chooses the template of an empty project, by name only · docs/decisions/agents.md
785 · A template goes into an existing repository only while that holds no code · docs/decisions/projects-tickets.md
786 · Approving a plan applies its template in one step, or changes nothing · docs/decisions/projects-tickets.md
787 · `plan.json` names the template its drafts were made for · docs/decisions/projects-tickets.md
788 · When no template fits, the agent names languages and packages, never a command or a program · docs/decisions/agents.md
789 · A new stack is built by an ordinary ticket, which only `setup.json` marks · docs/decisions/projects-tickets.md
790 · What the plan approved is decided anew in every attempt, on everything a manifest can fetch · docs/decisions/runloop.md
791 · The setup ticket may add a justfile, manifests and lockfiles without a person · docs/decisions/runloop.md
792 · Which ticket builds which screen is a field, and code acts on the field only · docs/decisions/projects-tickets.md
793 · A screen without a ticket never costs the plan · docs/decisions/projects-tickets.md
794 · A draft's screens are checked against `UI.md` as it is now, by who was done when it was made · docs/decisions/projects-tickets.md
795 · A block names only what the resolver did since a person last acted · docs/decisions/runloop.md
796 · Only a product problem that matters sends a ticket back; the reviewer labels it, code decides · docs/decisions/runloop.md
797 · Follow-ups are read from the approved reviews of merged tickets, never stored again · docs/decisions/runloop.md
798 · A paused run stays paused across a restart, and its timer is scheduled again · docs/decisions/runloop.md
799 · Resume takes a run id, and a timer only resumes the run it was set for · docs/decisions/runloop.md
800 · Quitting the app cancels only working runs · docs/decisions/runloop.md
801 · An interrupted run has its own state in the project header · docs/decisions/desktop.md
802 · Approval commits the UI spec as SpoolHQ's own files, one per screen · docs/decisions/projects-tickets.md
803 · A finished screen keeps its description unless the new spec has one · docs/decisions/projects-tickets.md
804 · A plan with a UI is approved only with a readable `UI.md` · docs/decisions/projects-tickets.md
805 · The UI's commits come before the stack and the tickets, and stay when a later step fails · docs/decisions/projects-tickets.md
806 · A ticket can't change the approved UI spec · docs/decisions/runloop.md
807 · Both agents get a ticket's screens from the default branch, through one function · docs/decisions/runloop.md
808 · A broken UI spec never stops a run, and its shared sections are never cut · docs/decisions/runloop.md
809 · A clash with the UI spec is weighed like any other problem · docs/decisions/runloop.md
810 · The reviewer gets the repo's own decisions · docs/decisions/runloop.md
811 · A finished screen always keeps its description · docs/decisions/projects-tickets.md
812 · A reference image goes straight to the default branch · docs/decisions/projects-tickets.md
813 · What the user says about an image stays in the workspace, and code adds it to the prompt · docs/decisions/projects-tickets.md
814 · The UI spec's text is read-only while planning runs and once the plan is approved · docs/decisions/projects-tickets.md
815 · The image routes also take the name as a query parameter, and `POST` for `PATCH` · docs/decisions/api.md
816 · One text editor for the task and the UI spec · docs/decisions/desktop.md
817 · The screens a ticket may name come from one reader, whatever their status · docs/decisions/projects-tickets.md
818 · The scheduler checks a ticket's screens against what its caller read · docs/decisions/projects-tickets.md
819 · An unknown screen in a planner draft is the user's to fix · docs/decisions/projects-tickets.md
820 · A ticket's size follows the work and its review, not a fixed range of hours · docs/decisions/projects-tickets.md
821 · Many small tickets are a warning, not an error · docs/decisions/projects-tickets.md
822 · The planner reads a chosen template in a view made by approval's own code · docs/decisions/projects-tickets.md
823 · The view is a locked folder in the user's cache, and an empty git repository · docs/decisions/projects-tickets.md
824 · An `allow_deletions` entry that matches no file is asked about once, then stored as a warning · docs/decisions/projects-tickets.md
825 · A dependency inside the repository is no package, and git's file list decides what is inside · docs/decisions/runloop.md
826 · What was let in as local is never an approval · docs/decisions/runloop.md
827 · A manifest problem before the agent starts goes to the agent, everything else blocks at once · docs/decisions/runloop.md
828 · An attempt counts once its prompt was written · docs/decisions/runloop.md
829 · A ticket may replace a recorded decision when its own text asks for it, and code checks the number · docs/decisions/runloop.md
830 · A superseded decision is marked in place, once, and never removed · docs/decisions/runloop.md
831 · The reviewer and the resolver are told what the guards refuse · docs/decisions/runloop.md
832 · Two attempts fail the same way only when what failed is the same, by a hash of the gates' output · docs/decisions/runloop.md
833 · Only what changes by itself is replaced before comparing, and never in an expected or actual value · docs/decisions/runloop.md
834 · cargo's own failures list names the failing tests, with the source of their binary · docs/decisions/runloop.md
835 · The retry prompt says which failing tests are fixed, new and still failing, only when both attempts tell · docs/decisions/runloop.md
836 · The implementer gets the gates' `CARGO_HOME`, read-only, through one mapping of tool folders · docs/decisions/agents.md
837 · A cargo login is denied to the agent and to the gates, in `~/.cargo` and in the gate cache · docs/decisions/agents.md
838 · A `Cargo.lock` that changed while the agent worked is put back, and the attempt goes on · docs/decisions/runloop.md
839 · That the agent couldn't run the checks is a warning per command, decided from the whole output · docs/decisions/runloop.md
840 · A review round that solved everything asked before is free, and `max_reviews` ends it · docs/decisions/runloop.md
841 · The resolver sends unfinished work back, and that isn't a change of the ticket · docs/decisions/runloop.md
842 · The resolver acts once per failure as T127 compares it · docs/decisions/runloop.md
843 · An egress check that fails pauses the run · docs/decisions/runloop.md
844 · The implementer is told what its sandbox can't do, and the install command brings what tests need · docs/decisions/runloop.md
845 · The Limits section holds four of the limits, and their numbers live with the run · docs/decisions/desktop.md
846 · The unblock queue is events in the run log, and a ticket stays `blocked` until its turn · docs/decisions/runloop.md
847 · All tickets of an unblock are checked before any is queued · docs/decisions/runloop.md
848 · A run records its mode, and a resumed run keeps it · docs/decisions/runloop.md
849 · `max_reviews` is 4 and `max_resolutions` is 2, with lower maximums · docs/decisions/runloop.md
850 · The user's default backend and model are copied into a new project · docs/decisions/projects-tickets.md
851 · `agents_problem` is the check a run makes, kept for 20 seconds · docs/decisions/api.md
852 · The daemon joins an item's correction with its verdict · docs/decisions/api.md
853 · The reason why agents can't start is one bar under the project's header · docs/decisions/desktop.md
854 · "Then continue with Run all" decides which route an unblock uses · docs/decisions/desktop.md
855 · The smoke command opens the pages, and a gate of its own judges its report · docs/decisions/runloop.md
856 · A page is due by the committed spec and the tickets, never by the worktree · docs/decisions/runloop.md
857 · Without a due shell, a page outside one is left out, not failed · docs/decisions/runloop.md
858 · `gates.smoke.ui_report` turns a missing report into a failure · docs/decisions/projects-tickets.md
859 · The prompts name the markers only where a page can be checked · docs/decisions/runloop.md
860 · The daemon tests start less instead of being split, and their CI limit is 45 minutes · docs/decisions/core.md
861 · An item may name a task runner's command only when the project declares it · docs/decisions/projects-tickets.md
862 · `inputs` names the files the user has to provide, and code checks them · docs/decisions/projects-tickets.md
863 · A ticket whose files aren't ready is blocked by a run without an attempt · docs/decisions/runloop.md
864 · The test guard counts tests in JS/TS too, and follows a test to another file · docs/decisions/runloop.md
865 · Rust tests are read from the text, in every `.rs` file · docs/decisions/runloop.md
866 · Cancelled and discarded work stays as a ref, and the run log says whose it is · docs/decisions/git-github.md
867 · A changed version runs the lock command without approval, but not what it could bring along · docs/decisions/runloop.md
868 · A first `Cargo.lock` is removed in SpoolHQ's own commit and costs no attempt · docs/decisions/runloop.md
869 · An internal error pauses the run, and the same one twice in a row blocks the ticket · docs/decisions/runloop.md
870 · Git is read-only for the implementer, and the worktree's `.git` is checked before SpoolHQ uses it again · docs/decisions/agents.md
871 · `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` is no longer set; the sandbox's own list hides Claude Code's credentials (replaces 98, 172, parts of 93 and 104) · docs/decisions/agents.md
872 · An implementer runs any command inside the sandbox (replaces 89 and part of 265) · docs/decisions/agents.md
873 · Cloud logins are denied to agents and gates · docs/decisions/agents.md
874 · A git repository made during a run loses its `.git`; one that was there before must be unchanged · docs/decisions/agents.md
875 · Every part of the task has an entry in the plan's `coverage`, and code only counts · docs/decisions/projects-tickets.md
876 · A declared route, query parameter and command must be named by an item of its ticket · docs/decisions/projects-tickets.md
877 · What the comparison with the task finds is asked about once, then stored with the plan · docs/decisions/projects-tickets.md
878 · Data folders that the task names are evidence without a setting · docs/decisions/projects-tickets.md
879 · A ticket that reads the data needs a number that the task doesn't give · docs/decisions/projects-tickets.md
880 · No prompt holds a value of the benchmark, and a test lists the words · docs/decisions/projects-tickets.md
881 · The documented example of a UI spec is a library app, and the word test covers the benchmark's subject · docs/decisions/projects-tickets.md
882 · The plan says how it read the task, and code checks only the form · docs/decisions/projects-tickets.md
883 · `understood` counts last when two answers are compared · docs/decisions/projects-tickets.md
884 · After approval the entries stay in `plan.json` · docs/decisions/projects-tickets.md
885 · A ticket's size is `expected_lines`, kept in `plan.json` · docs/decisions/projects-tickets.md
886 · A ticket above 800 lines is asked about once, then shown · docs/decisions/projects-tickets.md
887 · A worktree's `.git` with content that names no path blocks the ticket like any other change · docs/decisions/agents.md
888 · A night whose commit was already tested is skipped, also when that run was red · docs/decisions/core.md
889 · The plan and the run data are asked for separately, and lint keeps it so · docs/decisions/projects-tickets.md
890 · A plan in the repository is what the default branch's last commit says · docs/decisions/projects-tickets.md
891 · Each setting is shared or local, and one in the wrong file is an error · docs/decisions/projects-tickets.md
892 · The shared settings file may not use YAML aliases · docs/decisions/projects-tickets.md
893 · A save never moves the plan · docs/decisions/projects-tickets.md
894 · The status of an approved ticket in the repository is kept on this machine · docs/decisions/projects-tickets.md
895 · With the plan in the repository, the workspace holds drafts only · docs/decisions/projects-tickets.md
896 · The plan as a whole has a limit too: 2,000 files and 50 MB · docs/decisions/projects-tickets.md
897 · An error about another file than `project.yaml` names that file, also in the app · docs/decisions/projects-tickets.md
898 · SpoolHQ's own commits are pushed before anything after them counts, also with Always pull request · docs/decisions/git-github.md
899 · A template that is on GitHub is not taken back there · docs/decisions/git-github.md
900 · No agent changes `.spoolhq/` in a repository, wherever the project's plan is · docs/decisions/agents.md
901 · A changed plan is read back from its own commit before the branch moves · docs/decisions/projects-tickets.md
902 · The comparison with someone else's change is per file, against what the user opened · docs/decisions/projects-tickets.md
903 · The state entries are written before the approval's commit · docs/decisions/projects-tickets.md
904 · A draft that equals an approved ticket is a leftover, not an error · docs/decisions/projects-tickets.md
905 · An edit of an approved ticket commits without the tickets lock · docs/decisions/projects-tickets.md
906 · The CLI edits an approved ticket in a copy outside the repository, and keeps it when saving fails · docs/decisions/projects-tickets.md
907 · With the plan in the repository, `.spoolhq/` alone doesn't make a repository non-empty · docs/decisions/projects-tickets.md
908 · A ticket is done when its tag or its progress note is in the default branch's history · docs/decisions/projects-tickets.md
909 · A progress note counts only where `notes_home` says SpoolHQ's notes are · docs/decisions/projects-tickets.md
910 · Which tags are in the history is asked on every listing, in one git call · docs/decisions/projects-tickets.md
911 · `done` can't be set by hand for a ticket in the repository · docs/decisions/projects-tickets.md
912 · The remote's ticket tags are kept in `refs/spoolhq/tags/`, and SpoolHQ's fetch and push leave the user's tags out · docs/decisions/git-github.md
913 · All missing tags go in one push, and only a project that has some asks its remote at the start · docs/decisions/git-github.md
914 · A failed look at the remote blocks the ticket and ends the run, also unattended · docs/decisions/runloop.md
915 · A ticket whose merge is gone from main stays `ready` and stops the run · docs/decisions/runloop.md
916 · A ticket that someone else delivers during a run blocks that run, not the ticket · docs/decisions/runloop.md
917 · What is confirmed are the values that take effect, defaults included · docs/decisions/projects-tickets.md
918 · `settings_to_run` is the one gate, and it checks the commit that its settings come from · docs/decisions/projects-tickets.md
919 · The user's own change keeps a confirmation, and never gives one · docs/decisions/projects-tickets.md
920 · The confirmation is a hash of what was shown · docs/decisions/projects-tickets.md
921 · Names and values from the repository are shown with every invisible character written out · docs/decisions/projects-tickets.md
922 · `spool init` opens a repository that has a plan, and `POST /api/projects` refuses it · docs/decisions/projects-tickets.md
923 · An unconfirmed change pauses the run before the next ticket, attended or not · docs/decisions/runloop.md
924 · After the confirmation only an unattended run goes on by itself · docs/decisions/runloop.md
925 · A ticket's worktree leaves the plan out with git's sparse checkout, set only on the command line · docs/decisions/git-github.md
926 · The plan's index entries are set again after every agent and command, also when the folder is empty · docs/decisions/git-github.md
927 · Whether the base commit has a plan is one read-only `git ls-tree` per new worktree, in every project · docs/decisions/git-github.md
928 · The temporary worktree for SpoolHQ's own commits switches sparse checkout off, and adds with `--force` · docs/decisions/git-github.md
929 · What is written to `.spoolhq/` in a worktree that hides it is removed with a warning, not sent back · docs/decisions/runloop.md
930 · A move changes the place of the plan in one write of `project.yaml` · docs/decisions/projects-tickets.md
931 · `project.yaml` is cut and joined line by line, and the values are compared · docs/decisions/projects-tickets.md
932 · A comment that holds a local setting stays on this machine · docs/decisions/projects-tickets.md
933 · A failed move out of the repository is taken back completely only by the call that started it · docs/decisions/projects-tickets.md
934 · A plan that comes back unconfirmed stays unconfirmed · docs/decisions/projects-tickets.md
935 · The state file keeps the tracker reference of a done ticket · docs/decisions/projects-tickets.md
936 · A done ticket without a proof gets a tag only from the run log, else a note · docs/decisions/git-github.md
937 · `merge_in` hides a plan that comes with the merge · docs/decisions/git-github.md
938 · Files for SpoolHQ's own commits are named to git in a file, not on the command line · docs/decisions/git-github.md
939 · Moving a plan holds the project like deleting it · docs/decisions/runloop.md
940 · A move of the plan that is going on isn't one that was cut short · docs/decisions/desktop.md
941 · Whether it was an outage is asked of the host, never read from the error · docs/decisions/runloop.md
942 · The count of an outage is an event on its run, and only the source that was away ends it · docs/decisions/runloop.md
943 · In a run, a failed look at the remote pauses when GitHub is away · docs/decisions/runloop.md
944 · A start by hand fetches first in every project with a remote · docs/decisions/runloop.md
945 · Written acceptance cases wait in the workspace, named by run and ticket text · docs/decisions/runloop.md
946 · An agent that lost its provider gets no failure class · docs/decisions/runloop.md
947 · The last integration of a run is looked for on the remote before a new one · docs/decisions/runloop.md
948 · An outage is counted in tries, not in hours · docs/decisions/runloop.md
949 · While SpoolHQ looks at a folder, git starts no program of it · docs/decisions/git-github.md
950 · A subfolder of a repository is a kind of its own, `inside` · docs/decisions/projects-tickets.md
951 · A project is complete before its plan moves into the repository, so that step undoes nothing · docs/decisions/projects-tickets.md
952 · The remote of a new project must be there and have no branch, and is looked at before anything is made · docs/decisions/git-github.md
953 · `POST /api/projects` opens a plan with the source `plan`, by the same job as `spool init` · docs/decisions/projects-tickets.md
954 · Until T163 the app keeps a new project's plan on this machine · docs/decisions/desktop.md
955 · SpoolHQ brings its own Graphify · docs/decisions/codegraph.md
956 · Graphify's build is checked against the unpacked one, and its release is never the latest · docs/decisions/codegraph.md
957 · tree-sitter-groovy's licence is its declaration and the standard MIT text · docs/decisions/codegraph.md
958 · Graphify has a sandbox of its own on Linux, and no map without it · docs/decisions/codegraph.md
959 · A stop during the map ends the step; no map is one line · docs/decisions/codegraph.md
960 · The size in the texts comes from the table · docs/decisions/codegraph.md
961 · A description is kept apart by a mark on the machine, not by its text · docs/decisions/projects-tickets.md
962 · In an existing project, the user's own uncommitted text is `unconfirmed`, but agents still get it · docs/decisions/projects-tickets.md
963 · Code writes the text of a description, and the model only fills fields · docs/decisions/projects-tickets.md
964 · A new draft replaces the user's text only with `replace` · docs/decisions/projects-tickets.md
965 · The app part of T141 is T164 · docs/decisions/projects-tickets.md
966 · What a shortened description lost is kept in the mark, whole, until it is confirmed · docs/decisions/projects-tickets.md
967 · The bar doesn't say that no agent sees the user's own text · docs/decisions/projects-tickets.md
968 · A feature's state comes from its tickets, and a brief is a file with no state · docs/decisions/projects-tickets.md
969 · One plan waits at a time · docs/decisions/projects-tickets.md
970 · A changed brief stops the approval, with the digest in `plan.json` · docs/decisions/projects-tickets.md
971 · A feature's phases start after every kept ticket, edited drafts of the same feature included · docs/decisions/projects-tickets.md
972 · Finished tickets are one line for the planner, in a whole plan too · docs/decisions/projects-tickets.md
973 · The brief keeps the tag `<spec>` in the planner's prompt, and `CONTEXT.md` gets `<product>` · docs/decisions/projects-tickets.md
974 · A draft brief fails when the repository has another one with its id · docs/decisions/projects-tickets.md
975 · A brief that can't be read never stops a ticket · docs/decisions/projects-tickets.md
976 · Discarding a feature and the features' routes are T166 · docs/decisions/projects-tickets.md
977 · Discarding takes the edited drafts that the user agreed to lose · docs/decisions/projects-tickets.md
978 · Discarding reads the ticket files on this machine on their own · docs/decisions/projects-tickets.md
979 · What stands in the way is the refusal itself · docs/decisions/projects-tickets.md
980 · An old ETag of a feature is 412, like that of every other file · docs/decisions/projects-tickets.md
981 · A feature whose brief can't be read has an answer, with empty fields · docs/decisions/projects-tickets.md
982 · A planner writes only for the brief it read, by file name · docs/decisions/projects-tickets.md
983 · A backup that can't be removed doesn't undo a change · docs/decisions/projects-tickets.md
984 · A feature whose brief is gone stays listed, by its draft tickets · docs/decisions/projects-tickets.md
985 · A feature's design run answers with sections, and code puts them in · docs/decisions/projects-tickets.md
986 · In the committed spec no screen needs a way in, and in a feature's only its own · docs/decisions/projects-tickets.md
987 · A gone screen takes the `from` lines that name it along · docs/decisions/projects-tickets.md
988 · A missing reference image and a shell count as "write again" too · docs/decisions/projects-tickets.md
989 · An edited draft of another plan stops a feature's design run · docs/decisions/projects-tickets.md
990 · An edited draft is not used when the approved spec changed after it · docs/decisions/projects-tickets.md
991 · The answer "no screens" isn't kept · docs/decisions/projects-tickets.md
992 · The two design prompts share macros, not a base template · docs/decisions/projects-tickets.md
993 · Generate plan or New work is one answer of the daemon · docs/decisions/projects-tickets.md
994 · An image named for another feature isn't sent, by its name alone · docs/decisions/projects-tickets.md
995 · Before the brief is saved the app says what is in the way, afterwards the daemon · docs/decisions/desktop.md
996 · Trying again never makes a second brief or image · docs/decisions/desktop.md
997 · With draft tickets a brief can only be saved, not planned · docs/decisions/desktop.md
998 · Generate plan in the Spec tab is off while a draft waits · docs/decisions/desktop.md
999 · Dialogs handle Escape themselves, and open again when the browser closes them · docs/decisions/desktop.md
1000 · Existing code is checked last, when the project is complete · docs/decisions/projects-tickets.md
1001 · `complete` says that a cancel keeps the project · docs/decisions/api.md
1002 · Checking a command is a job in a temporary copy, and `commands/test` is gone · docs/decisions/api.md
1003 · Only failed checks are kept, by command and text · docs/decisions/projects-tickets.md
1004 · Saving a command confirms that command and nothing else · docs/decisions/projects-tickets.md
1005 · The commands can't be changed while a run is active · docs/decisions/projects-tickets.md
1006 · A merge that waits names the files · docs/decisions/runloop.md
1007 · Check sends the install command along · docs/decisions/desktop.md
1008 · The line for a plan that stayed here is T172 · docs/decisions/desktop.md
1009 · Existing code is a second kind of the same stack choice · docs/decisions/projects-tickets.md
1010 · The stack is read from the default branch's last commit · docs/decisions/projects-tickets.md
1011 · `[tool.poetry]` without `[project]` is Poetry too · docs/decisions/projects-tickets.md
1012 · A few `.py` files don't make a Go, Java or Ruby project Python · docs/decisions/projects-tickets.md
1013 · A `pyproject.toml` without `[project]` counts as none · docs/decisions/projects-tickets.md
1014 · An approval counts only for its own ticket · docs/decisions/projects-tickets.md
1015 · In existing code a version that isn't exact waits for a person · docs/decisions/runloop.md
1016 · Removed package settings are asked about before locking, removed packages at the merge · docs/decisions/runloop.md
1017 · Requirements count as moved only within one folder, into the first `[project]` table · docs/decisions/runloop.md
1018 · The reviewer's rule about product code is for this ticket alone · docs/decisions/runloop.md
1019 · "T12 sets this up" shows after the approval, for a command that is `just <name>` · docs/decisions/desktop.md
1020 · Checking a command that waits for its ticket is off, with that reason · docs/decisions/desktop.md
1021 · Why a project can't be set up comes before the other reasons · docs/decisions/desktop.md
1022 · A test that the setup ticket leaves out is reported although the change didn't cause it · docs/decisions/runloop.md
1023 · The planner sees the lines that SpoolHQ adds to the setup ticket, word for word · docs/decisions/projects-tickets.md
1024 · Why a plan stayed is a file of its own in the run data · docs/decisions/projects-tickets.md
1025 · The reason for uncommitted changes is a fixed sentence · docs/decisions/projects-tickets.md
1026 · The groups by feature come from the tickets, not from the list of features · docs/decisions/desktop.md
1027 · Opening a group whose tickets are all done and hidden turns on Show done · docs/decisions/desktop.md
1028 · The id of a brief that is gone isn't a button · docs/decisions/desktop.md
1029 · The rows don't get the feature's id in the list by status · docs/decisions/desktop.md
1030 · Ticket titles break anywhere, in a column of at least 192 pixels · docs/decisions/desktop.md
1031 · What a feature's design run replaces is kept in one file with both texts · docs/decisions/projects-tickets.md
1032 · An edited `UI.md` is discarded like an edited draft · docs/decisions/projects-tickets.md
1033 · With nothing kept, both files go · docs/decisions/projects-tickets.md
1034 · A draft kept for another feature goes with the feature it was made for · docs/decisions/projects-tickets.md
1035 · A design run writes only for the brief it read, under the ticket lock · docs/decisions/projects-tickets.md
1036 · The record alone says whose draft it is, also with `ui_spec: false` · docs/decisions/projects-tickets.md
1037 · The question joins the edited drafts with "and" · docs/decisions/projects-tickets.md
1038 · A bug is a second kind of brief, told by its id's letter · docs/decisions/projects-tickets.md
1039 · Inside, a brief is named by its path in the plan's folder · docs/decisions/projects-tickets.md
1040 · The agents read `# Bug: <title>`, and their prompts stay as they are · docs/decisions/projects-tickets.md
1041 · A heading in a report gets two levels deeper, and an open code block is closed · docs/decisions/projects-tickets.md
1042 · A bug's ticket names screens and builds none · docs/decisions/projects-tickets.md
1043 · A bug's image goes to no design run, the whole product's included · docs/decisions/projects-tickets.md
1044 · Approving a bug leaves a drafted `CONTEXT.md` uncommitted · docs/decisions/projects-tickets.md
1045 · The missing expectation is an uncovered part · docs/decisions/projects-tickets.md
1046 · The kind can't be changed while an answer is missing · docs/decisions/projects-tickets.md
1047 · The design run's prompts are a file of their own · docs/decisions/projects-tickets.md
1048 · The bug proof is a module of the run loop, not of the gates · docs/decisions/runloop.md
1049 · `T000` is the folder of the proof's worktree · docs/decisions/runloop.md
1050 · Git writes the test files into the old code · docs/decisions/runloop.md
1051 · A renamed test's old path goes too · docs/decisions/runloop.md
1052 · A changed link is left out and named · docs/decisions/runloop.md
1053 · The tests that fail without the fix aren't in `failing_tests` · docs/decisions/runloop.md
1054 · Only the same test files passing again are no progress · docs/decisions/runloop.md
1055 · Jest's tests are read for the bug proof alone · docs/decisions/runloop.md
1056 · The reviewer gets the run note when no test was changed · docs/decisions/runloop.md
1057 · A found high-entropy value is also redacted in an attempt's subfolders · docs/decisions/runloop.md
1058 · Import cycles come from a raw graph of their own · docs/decisions/codegraph.md
1059 · An import of a module in a package isn't one of its `__init__.py` · docs/decisions/codegraph.md
1060 · Imports for types only are no cycle · docs/decisions/codegraph.md
1061 · The audit uses the command check's worktree · docs/decisions/runloop.md
1062 · The audit holds the project for as long as it goes on · docs/decisions/runloop.md
1063 · Lint or tests that take too long are a failed part, an install is a finding · docs/decisions/runloop.md
1064 · The audit keeps no output of a command · docs/decisions/runloop.md
1065 · One finding per file and pattern for secrets, per file for lint · docs/decisions/runloop.md
1066 · What a part without a full result didn't find isn't gone · docs/decisions/runloop.md
1067 · A found secret is also taken out of paths and test names · docs/decisions/runloop.md
1068 · Secrets in git's history are T174 · docs/decisions/runloop.md
1069 · An uncertain secret is a kind of its own · docs/decisions/runloop.md
1070 · The tests share one temporary folder that goes with them · docs/decisions/core.md
1071 · Each source of points gives a file at most one point · docs/decisions/runloop.md
1072 · Documentation and data are never picked for the agent · docs/decisions/runloop.md
1073 · The agent gets a fresh copy of the commit · docs/decisions/runloop.md
1074 · An audit keeps no transcript of its agent · docs/decisions/runloop.md
1075 · A report carries every earlier finding of an agent · docs/decisions/runloop.md
1076 · The same kind at the same place is the same finding · docs/decisions/runloop.md
1077 · A single finding that can't be read is dropped, not the answer · docs/decisions/runloop.md
1078 · A damaged choice refuses the audit · docs/decisions/runloop.md
1079 · An unattended run keeps what the user left out before · docs/decisions/runloop.md
1080 · What an agent takes an uncertain secret for is T174 · docs/decisions/runloop.md
1081 · One check at the end of every worker · docs/decisions/runloop.md
1082 · A run that nothing works on is blocked, not paused · docs/decisions/runloop.md
1083 · The run is recorded before its ticket · docs/decisions/runloop.md
1084 · A cancelled run whose attempts can't be kept keeps its worktree · docs/decisions/runloop.md
1085 · An event may have 128 KiB · docs/decisions/runloop.md
1086 · The daemon's service checks a note's length, not the API's schema · docs/decisions/runloop.md
1087 · The files with conflicts are noted on the run · docs/decisions/runloop.md
1088 · An error after the merge is finished by a resume · docs/decisions/runloop.md
1089 · An unattended run goes on after a ticket that can't start, not after an internal error · docs/decisions/runloop.md
1090 · A review is answered when an attempt began after it · docs/decisions/runloop.md
1091 · A gate's command is stopped with `ProcessTree` on every system, after a normal exit too · docs/decisions/runloop.md
1092 · Every acceptance case starts clean; only cases that read share a started app · docs/decisions/runloop.md
1093 · The file-size gate leaves out what the implementer may never change · docs/decisions/runloop.md
1094 · A ticket's size is its changed lines, up to `context.max_ticket_lines`, and hours limit nothing · docs/decisions/projects-tickets.md
1095 · Windows and macOS run a shorter set of the every-call tests, and the daemon job's limit is 70 minutes · docs/decisions/core.md
1096 · A role has its own effort level, checked against its backend and never against its model · docs/decisions/agents.md
