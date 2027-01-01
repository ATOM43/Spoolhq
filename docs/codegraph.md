# Code graph

Most of an agent's steps go into exploring the repository (the T29 token study). To cut that, the implementer's, the planner's and the reviewer's prompts carry a short **code map**: the summary of a [Graphify](https://github.com/Graphify-Labs/graphify) graph of the code. It lists the most connected symbols, surprising connections, import cycles and groups of related symbols. The code is in `services/codegraph/` (it imports no other service; plain paths in, text out), and the wiring is in `services/runloop/prompting.py` and the context pack ([context](context.md)).

## SpoolHQ brings Graphify

SpoolHQ downloads its own Graphify program once, at the first map that is wanted. Nobody has to install anything, and a `graphify` on `PATH` is neither used nor changed. The programs are built in this repository ([packaging](packaging.md#graphify)) and published as a GitHub pre-release. `services/codegraph/program.py` has a table with the version, the revision and, for each system, the name, the size and the SHA-256. No setting changes it, and nothing whose SHA-256 isn't in it is ever started.

`spool agents`, `GET /api/agents` and the app's Settings say one of:

```text
Graphify 0.9.92 · ready
Graphify 0.9.92 · is downloaded when it is first needed (44 MB)
Graphify · not available on this system
```

### The download

- **When**: at the first map. Never when SpoolHQ starts, and never with `context.code_map_chars: 0`.
- **Where**: `<SpoolHQ home>/tools/graphify/<version>-<revision>/`, readable and executable only for the user.
- **How**: over HTTPS without a login. A redirect is followed only to an HTTPS address of `github.com` or `*.githubusercontent.com`. It stops as soon as more bytes come than the table says. Then the size and the SHA-256 are checked, and only then the file is moved into place.
- **Once**: a file lock lets one download run for all projects; the others wait for it.
- **At most 5 minutes**, the wait included. A cancel, a pause or a shutdown stops it, within the 10 s that a silent server is given.
- **Before every map** the SHA-256 is checked again. A changed file is removed and fetched anew once.
- **A new version** is fetched beside the old one. If that fails, the old one is used while it is still intact and in the table. Older ones are removed after the first map with the new one.

### Without a map

The work goes on without a map, and one line says why: in the run's events, in the plan's log or on `spool review`'s stderr. The app shows it in the run's transcript and at the planning step. The run or planning doesn't try again; the next one does.

```text
no code map: Graphify couldn't be downloaded (GitHub answered 404)
no code map: Graphify's sandbox can't start: `bwrap` is not on PATH. …
no code map on this system yet
```

While it works, the same place says "getting Graphify 0.9.92 (44 MB), once", then "mapping the code" and "mapped the code in 25 s".

## Offline, and in a sandbox

Graphify reads code that SpoolHQ doesn't trust, so its program and its output aren't trusted either. It always runs with `GRAPHIFY_BACKEND=none` and `extract --code-only`: a local AST pass, no LLM. Every call is an argument list. A full map may take 10 minutes and an update 2; then, or on a cancel, the whole process tree is stopped. Graphify's own Claude Code skill, MCP server and git hooks are never installed.

### The sandbox

On Linux it always runs under `bwrap` (`services/codegraph/sandbox.py`):

- It sees `/usr`, the code read-only, its own output folder and its program. `/bin`, `/lib`, `/lib64` and the like are shown as the system has them, a link or a folder.
- It has no network, an empty `/tmp` and an environment of three variables.
- The rest of the project's git folder isn't there. Of a checkout's own `.git` only `info/exclude` is, since a remote's address in it can hold a login. A link that leads out of the code leads nowhere.
- A folder that contains the SpoolHQ home or a login such as `~/.ssh` isn't mapped.

Without a working `bwrap` there is no map. The project's `gates.sandbox.enabled` switch doesn't change this.

**On macOS and Windows there is no sandbox yet.** Graphify runs there as the user, with the allowlisted environment of the agents ([agents](agents.md#the-environment-allowlist)), so without API keys. macOS gets one with the gates' in [T119](plan/T119-the-gates-run-in-a-sandbox-on-macos.md).

## When it runs

- **Implementer**: in the run's worktree, after the worktree is created and before the first attempt. Before a retry it runs again only if the code changed: the worktree's `HEAD` moved (the last attempt committed something) or there are uncommitted changes (a merge being resolved). A retry with the same code reuses the map.
- **Reviewer**: in the same worktree, after the gates pass, again only if the code changed since the last map; the attempt after a rejection reuses it. `spool review` builds it for the folder it reviews.
- **Planner**: on the project's checkout, read-only, before the plan run starts.

## Imports for the audit

The [audit](audit.md#import-cycles) asks which file imports which. The map's own `graph.json` can't say: it is undirected, so of two files that import each other only one direction is left. `import_edges` (`services/codegraph/imports.py`) therefore runs `extract --code-only --no-cluster --force` into a temporary folder, under the same lock and sandbox, and reads the raw edges. The cache stays as it is.

Only file-to-file edges with the relation `imports` or `imports_from` count, without those marked as types only. An edge to a symbol follows a re-export to where it is defined, which is another file than the one that is loaded, so it isn't used as such. `from package import module` also gives an edge to the package's `__init__.py`. It is dropped unless the same line imports a symbol, since it would put whole packages into one cycle.

Checked on this repository's daemon: of 2,241 imports between its files, 2,238 are in the raw graph.

## The cache

Graphify keeps a content-hash cache (`graphify-out/cache/ast/v<version>-…/`, plus `manifest.json`). A later `extract` against the same output folder re-processes only the files whose content changed, even from a different checkout path. SpoolHQ keeps that cache once per project, outside the repository:

```text
<workspace>/.spoolhq/codegraph/
  lock              an OS file lock while a refresh runs
  current.json      {"build": "b-<id>", "version": "0.9.92-2"}
  b-<id>/graphify-out/  the current build: cache/, manifest.json, graph.json, GRAPH_REPORT.md
```

What Graphify 0.9.92 offers, checked with `--help` and by running it:

- `graphify extract <path> --out DIR` writes everything to `DIR/graphify-out/`, cache included, and nothing into `<path>`. So SpoolHQ points Graphify at its cache instead of copying a cache into the worktree.
- `graphify update <path>` has no `--out`; it writes to `<path>/graphify-out/`. SpoolHQ doesn't use it. An incremental `extract` does the same job.
- `graphify cluster-only DIR --no-label --no-viz` writes `DIR/graphify-out/GRAPH_REPORT.md` and no `graph.html`.

A refresh:

1. Takes the cache's file lock. If another run holds it, the refresh gives no map instead of waiting.
2. Reads `current.json`. If it was written by another version or revision of Graphify, it deletes the whole cache.
3. With a current build, copies it to `tmp-<id>/` and runs `graphify extract <checkout> --code-only --out tmp-<id>`: an **update**, which re-processes only changed files. Without one, it runs the same command into an empty folder with `--force`: a **full build**.
4. Runs `graphify cluster-only tmp-<id> --no-label --no-viz` for the report.
5. Saves the build atomically: it renames `tmp-<id>` to `b-<id>`, writes the new pointer to a temp file and `os.replace`s it over `current.json`, then deletes the old build. A crash at any step leaves the previous pointer and build untouched, and leftovers are deleted on the next refresh.

If an update fails, SpoolHQ deletes the cache and does one full build. If that fails too, the run carries on [without a map](#without-a-map). A cancel or a missing sandbox leaves the cache as it was.

## Never committed by SpoolHQ

The cache lives in the workspace, never in the repository. Graphify runs from the cache folder with `--out` there, so it writes nothing into the worktree. If an agent creates an untracked `graphify-out/` anyway, the integrator's diff guard drops it as build junk ([integration](integration.md)). A project that commits its own graph (SpoolHQ's own repository does) keeps it: files under `graphify-out/` that the default branch already tracks are committed like any other change, and the run log names them. SpoolHQ never adds a graph a project doesn't track.

`spool prompt show` doesn't run Graphify, since that would build the cache. It ends its stderr notes with `Code map: not included here (built only during runs).` (left out when `context.code_map_chars` is 0).

## In the prompt

From `GRAPH_REPORT.md`, the prompt keeps the Summary, God Nodes, Surprising Connections, Import Cycles and Communities sections. It leaves out the title (it names SpoolHQ's temp folder), the build commit, the list of placeholder community names, knowledge gaps and suggested questions (which tell the reader to run Graphify).

The map is its own `<code_map>` block under "Code map", after the notes. Its text is untrusted: it is escaped and fenced like the other blocks ([context](context.md#untrusted-text)). It is capped at `context.code_map_chars` (default 8,000; `0` turns the map off and Graphify is never run) and counts against `context.max_chars`. It is filled last, so the notes come first. When it is too long, the least connected communities (fewest `Nodes (N)`) are dropped first, and a note says how many were kept (`[trimmed: kept the 40 most connected of 161 parts]`). The reviewer gets it with the same cap ([review](review.md#the-product), 748). Every backend gets it the same way, as part of the prompt.

## AI labels later

The communities are named `Community 0`, `Community 1`, … because the report is built with `--no-label`. Graphify can name them, and add semantic edges from docs, with an LLM (`graphify extract` without `--code-only`, `graphify label`, a `--backend`). SpoolHQ doesn't do that yet. A later switch would:

- set a backend, pass its key to Graphify only and let it out of the sandbox's empty network;
- drop `--code-only` and `--no-label`;
- rely on the per-project cache. Graphify's semantic cache is keyed by file content like the AST cache, so each run pays for the files that changed since the last run, not for the whole repository. That is why the cache lives per project and survives runs.

## SpoolHQ's own graph

This repository doesn't commit a graph: `graphify-out/` is in `.gitignore` (DECISIONS 397), and SpoolHQ's runs keep their own cache in the workspace. To have one for your own reading, install Graphify yourself (`uv tool install graphifyy==0.9.92`; SpoolHQ doesn't use that one) and build it offline:

```sh
GRAPHIFY_BACKEND=none graphify extract . --code-only
graphify cluster-only . --no-label
```

Then read `graphify-out/GRAPH_REPORT.md`; `graphify query` and `graphify path` may be used read-only. The graph can be stale, so trust the code when they disagree.
