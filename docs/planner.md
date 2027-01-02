# Planner

The planner turns a project's spec into draft tickets. A read-only agent reads `CONTEXT.md` (and the repository, to see what already exists) and answers with a `<plan>` JSON block; SpoolHQ validates it and writes one `draft` ticket file per ticket. You review and edit the drafts, then `spool plan approve` moves them all to `ready`. **Nothing runs until approval**: the scheduler only picks `ready` tickets.

The code is `services/planner/`: the plan schema in `model.py`, parsing and checking in `validate.py`, the prompt in `prompt.py` and the design run's in `ui_prompts.py`, draft files, hashes, re-plan merging and approval in `store.py`, `generate_plan()` in `planner.py`, the screens' checks in `screens.py`, and the design run in `ui_spec.py`. The default prompt is `services/context/prompts/planner.md.j2`. It may import `services.agents`, `services.context`, `services.projects`, `services.scheduler`, `services.stack`, `services.tickets` and `services.uispec`, not `services.review`, `services.runs` or `services.tracker` (an import-linter contract checks this). `spool plan generate|show|approve` (in `cli/plan.py`) call it directly; the daemon runs it on a worker thread for the API (`services/runloop/planning.py`, `PlanJobs`).

## Inputs

| Input | Where from | Trusted |
| --- | --- | --- |
| The spec | `<workspace>/CONTEXT.md`; missing is an error: `no CONTEXT.md in …: write the spec there first` | no |
| A template description | `--template-description FILE` (the API's `template_description`); without one, the plan's `TEMPLATE.md`, written by `spool init --template` ([templates](templates.md)); otherwise none | no |
| The kept tickets | Every ticket the plan must not touch (see [re-planning](#re-planning)). A `done` one is one line: id, title and [feature](#planning-one-feature). An open one comes with its body | no |
| A code map | The Graphify summary of the project's checkout, built through the daemon's plan jobs unless [there is none](codegraph.md#without-a-map) or `context.code_map_chars` is 0, cut to that cap ([code graph](codegraph.md)); `spool plan generate` without the daemon has none | no |
| Evidence | Concrete values from the project's own files, from `collect_evidence` (`services/planner/evidence.py`), most useful first: each file of the [sample data](#the-sample-data) (path, headers or top-level keys, row or record count, the first and last three records, and each numeric column's smallest and largest value) after its totals, then, for a repo not made from a template that has a test command, the assertion lines with a number or quoted string in its tracked test files (`gates.test_paths`). Capped at `context.evidence_chars` and at what the spec and code map leave of `context.max_chars`; whole sources are dropped from the end, and a note names them (`[trimmed: kept the first 2 of 5 evidence sources; left out: …]`). No sources is an empty inventory and no block | no |
| The planning rules | The prompt template | yes |
| The test command | `commands.test` in `project.yaml` | yes |

Untrusted text is only ever a variable in the sandboxed template, never template source, and sits in its own tag block (`<spec>`, `<template>`, `<kept_tickets>`, `<code_map>`, `<evidence>`) with its closing tag escaped inside it, as for the implementer ([context](context.md#untrusted-text)). A spec containing `{{ 7*7 }}` or `</spec>` renders as plain text.

### The sample data

`context.sample_data_dir` names its folder. Without it, the planner gets the top-level folders that the spec names with a slash (`data/`, also in `data/2024/a.csv`) and that hold committed CSV, TSV, JSON or JSONL files, at most three, in the order the spec names them (T134). Only files committed on the default branch count, and a link is never followed. At most 50 files per folder and 5 MB per file are read.

- **Totals** come first: how many data files the folder has, and the rows in all its CSV and TSV files.
- **The smallest and the largest value** of each numeric column of a CSV or TSV file, each with its whole row, so that a peak in the middle isn't missed. A column is numeric when every cell that isn't empty (or `n/a`, `null` and the like) is a number. A file gets at most 4,000 characters of them and says when columns are left out; a line is cut at 240 characters like any other.

The [acceptance cases](gates.md#acceptance) are written from the same evidence.

Invalid ticket files stop the planner before it starts (`some ticket files are invalid; fix them first (spool plan check): …`), since it can't tell which tickets to keep.

The UI spec is one more input, in `<ui_spec>`, when the project has a UI: see the next section.

## Choosing the stack

A project whose repository is still empty needs no commands to be planned: planning first chooses one of the [built-in templates](templates.md#sources) from the spec, and [approval](#approval) puts it into the repository. When none fits, it names [a new stack](#a-new-stack) instead. The code is `services/stack/`: when a stack is chosen in `choice.py`, the agent in `choose.py`, a new stack in `new_stack.py`, applying either in `apply.py`. A project that has code but no test command gets a [setup ticket](#existing-code-without-a-test-command) instead.

**When.** All of this must hold (`can_choose`):

- `project.yaml` has no command at all and no `template`.
- The project is a whole repository, with the default branch checked out and a commit on it.
- The tracked files are only `README*` and `LICENSE*` at the root, `.gitignore`, and files under `docs/`.

**The agent.** One read-only run of the planner's backend, with at most 5 turns and the per-ticket budget. Its prompt ([`stack.md.j2`](../daemon/src/spoolhq/services/context/prompts/stack.md.j2)) can't be overridden and gets `spec`, `templates` (each built-in's `name`, `summary` and `description`) and `previous_errors`. It answers with one block:

```text
<stack>{"template": "fastapi-react", "reason": "…"}</stack>
```

Only a built-in's name counts, or `null` when none fits; the reason is one line of at most 300 characters, and any other key is refused. An invalid answer is asked again once with the errors. **No command ever comes from the agent**: they are read from the built-in's contract, or fixed for a new stack. With `null` and no stack, the plan ends with `No built-in template fits this spec: <reason>. SpoolHQ can set up Python, Node and Rust projects itself; for anything else, set the commands in project.yaml`. To get another template, name it in the spec and plan again.

**The choice** is `<workspace>/.spoolhq/stack.json`: `template` or `stack`, `version` (SpoolHQ's), `reason`, and `inputs`, a hash of the spec, the prompt and the built-ins' contracts. While the hash is the same, a re-plan uses it again without an agent.

**Nothing in the repository or `project.yaml` changes while planning.** The design run, the planner and the plan checks work with the settings the project will have (commands, coverage, acceptance folder), held in memory. Both agents get the template's description; the design run is told that its files aren't there yet, and the planner reads them in a view.

### What the planner reads

With a chosen template the planner works in **a view**: a copy of the project as the first ticket will find it (`planner_files` in `services/stack/view.py`). It holds the default branch's committed files with the rendered template on top, put together by the code that [approval](#approving-a-plan-with-a-stack) uses: your files win, and `.gitignore` files are merged. A committed link that leads out of the view is left out.

- It is a private folder (mode 0700) in `~/.cache/spoolhq/plan/` (under `XDG_CACHE_HOME` when set): Codex refuses shared temp folders, and agents can't read the SpoolHQ home. It is an empty git repository of its own, because Codex doesn't run outside one.
- The agent's read-only policy covers this folder only, and it is checked for [agent settings](agents.md#repo-safety) as the repository is.
- It is deleted when the planner ends, whatever the outcome. Each view holds an OS lock while it is used, so the next plan of any project deletes those that a killed daemon left and no others.
- **Something in the template's way** ends the plan before the planner starts, with approval's own message: `cannot apply fastapi-react; nothing changed: justfile is in the way: git doesn't track it. Commit or move it`.

Every other project (files of its own, an applied template, a new stack, existing code to set up) is planned in its repository.

### A new stack

When no template fits, the agent names the stack itself:

```text
<stack>{"template": null, "reason": "…", "stack": {"summary": "…", "languages": ["python"], "dependencies": {"python": ["typer", "pytest", "ruff"]}}}</stack>
```

- `languages`: one to three of `python`, `node` and `rust`, each once. `dependencies` has exactly these keys, each with at most 40 direct dependencies by name; a name must be one its registry (PyPI, npm, crates.io) allows. `summary` is one line of at most 300 characters. A template together with a stack is refused.
- **The programs come from code**: `just` always, `uv` for Python, `node` and `pnpm` for Node, `cargo` for Rust, looked up on the gates' `PATH`. A missing one ends planning with `This stack needs uv, which isn't installed`, also when a stored choice is used again.
- **The commands are the same for every stack**: `just install`, `just lint`, `just test`, `just format`, `just format-check` (`format_check`) and `just lock`; no `smoke` and no `start`. The planned project has no template and no `TEMPLATE.md`.

**The setup ticket.** The planner gets the summary, the dependencies and the commands in `<new_stack>`. Its first ticket sets the project up: no `depends_on`, only the skeleton and one test per language, and every other ticket depends on it, directly or not. Code checks the dependencies on the answer (asked again once, like any other error) and adds to the ticket's scope what the justfile, the manifests and `.gitignore` must hold, with the approved dependencies. `just install` also has to download what lint and the tests need, a browser included, and browser tests belong in `just test` only if they start and stop their own server (T129): the implementer can't download or serve anything itself. A browser test runner is on the list only when the spec needs browser tests. `plan.json` records the stack and the ticket's id, after renumbering.

You can edit that ticket. If you re-plan after that, it stays the setup ticket and the planner is told to plan no second one. The plan can't be approved (`setup_ticket` in its problems) when the ticket is gone or an open ticket no longer depends on it.

## Existing code without a test command

When a project has code, no `test` command and no template, planning first finds out how to give it one (T171). The plan's first ticket then adds install, lint and test, for a plan of the whole product, [a feature](#planning-one-feature) and [a bug](#planning-a-bug). The code is `services/stack/`: what is there in `existing.py`, the agent in `packages.py`.

**What is there** is found by code in the default branch's last commit. Nothing of the repository runs, and a link is never read.

| Found | Language | Package manager |
| --- | --- | --- |
| `pyproject.toml`, `requirements*.txt`, or only `.py` files | Python | uv |
| `package.json` | Node | by the nearest lockfile, in its folder or above: `pnpm-lock.yaml` pnpm, `package-lock.json` npm, `yarn.lock` yarn; without one npm |
| `Cargo.toml` | Rust | cargo |

Manifests count in the root and up to two folders deep, without `node_modules`, `.venv`, `vendor`, `target`, and folders named `test`, `tests`, `example`, `examples` or `fixtures`. `.py` files alone don't count beside a `go.mod`, `pom.xml`, `build.gradle` or `Gemfile`.

**When it isn't possible**, planning is refused before an agent starts: `SpoolHQ can't set up tests for this project itself: it uses Poetry. Set the test command in Settings`. The middle part is the reason:

- `it uses Poetry`: a `poetry.lock`, or `[tool.poetry]` without a `[project]` table
- `pnpm-lock.yaml and yarn.lock are both there`, with ` in web` for a subfolder
- `it has no Python, Node or Rust code that SpoolHQ finds`
- `web/package.json can't be read`
- `its branch main isn't checked out`, `it is a folder inside another repository`, `git can't read it`

A missing program (`just` always, `uv`, `node` with its package manager, `cargo`) says `This stack needs uv, which isn't installed`, as for a new stack.

**The agent.** One read-only run of the planner's backend, with at most 15 turns, two attempts and the per-ticket budget. It reads the repository and names only the development packages that are missing: a test runner and a linter, where none is there. Its prompt ([`setup.md.j2`](../daemon/src/spoolhq/services/context/prompts/setup.md.j2)) can't be overridden and gets `languages`, `manifests` (each with the packages it declares), `commands` (those that are set), `missing`, `tests` (at most 100 files that match `gates.test_paths`) and `previous_errors`. It answers with one block:

```text
<setup>{"reason": "…", "packages": {"python": ["pytest", "ruff"]}}</setup>
```

Exactly the languages found, at most 10 names each. A name that its registry doesn't allow, a package that is declared already, a version, a path, a command or any other key is refused. The answer is kept in `stack.json`, with `code` for what was found, and is used again while the manifests, the prompt and the set commands are the same.

**The commands** are `just install`, `just lint`, `just test` and `just lock`, each only when it isn't set. There is no format command: it would rewrite every file. A command that is set stays, and the ticket writes no recipe for it.

**The setup ticket** follows the rules of a new stack's: it comes first, every other new ticket depends on it, and it builds no screen. Code adds to its scope (`code_scope`) the lines below. The planner sees them word for word in `<added_scope>` and is told that its own scope for that ticket holds only what is special about this project. Code drops nothing that it repeats all the same.

- the missing recipes, in the justfile that is there or a new one, and what `just lock` and `just install` may do
- the approved packages with exact versions, as development dependencies in the manifest that is there; everything else declared stays as it is
- for Python without a `[project]` table, one in a `pyproject.toml` with the packages of `requirements*.txt` exactly as they stand
- no change to product code or an existing test. A linter rule that the code doesn't pass is switched off in the settings, and a test that fails already is left out by its name, each with a comment
- at least one test that runs

The design run hears nothing of a stack: the code is there, and it reads that.

## The design run

Every ticket runs in a fresh session, so without a shared picture each UI ticket guesses one. Before the planner, a read-only agent therefore writes one [UI spec](ui-spec.md) for the whole plan, from the app and from `spool plan generate` alike. `author_ui_spec` (`services/planner/ui_spec.py`) runs the agent and checks its answer; `ensure_ui_spec` (`services/runloop/ui_spec.py`) decides whether a run is needed and keeps the draft. `context.ui_spec: false` in [project.yaml](project-yaml.md) skips it, and planning is as if it didn't exist.

It has the planner's role, model and policy, works in the project's repository, and gets 60 turns and the planner's token limit, counted separately. Its inputs are the task (`CONTEXT.md`), the template description, the code map (none from `spool plan generate`), the format, the reference images, and:

- **The UI files**, in `<ui_files>`: the tracked files that end in `.tsx`, `.jsx`, `.vue`, `.svelte`, `.astro`, `.html`, `.jinja`, `.j2`, `.erb`, `.blade.php`, `.dart`, `.qml`, `.ui` or `.xaml`, without test files (`gates.test_paths`) and links, sorted, at most 8,000 characters, with a note that counts the ones left out. A hint for where to look, not proof that a UI exists. No such files, no block.
- **The routes found by code**, in `<routes_found>`, one JSON object per line with the route and up to three of its files, at most 60 with a note about the rest. `services/planner/ui_routes.py` reads the tracked files' text from git's index, without test files, and finds a `path` property or attribute with a literal string in `.ts`, `.tsx`, `.js`, `.jsx`, `.vue` and `.svelte` files, and the page files `app/**/page.{tsx,jsx,ts,js}` and `routes/**/+page.svelte` in any folder (groups like `(shop)` and slots like `@modal` are not part of the route). Empty values, `*`, values with spaces and everything under `/api` are left out. None found, no block.
- **Earlier decisions**, in `<earlier_decisions>`, when `UI.md` is there as SpoolHQ wrote it and has screens: the id and route of each screen, the text of `## Assumptions`, and the full text of each `new` screen that isn't built yet, which means that no UI file mentions the last fixed part of its route and no found route has it. At most 40,000 characters. Nothing else of the last spec is sent: what it says about the app as it was would be copied.

The run starts from the code: it lists the screens that exist with their routes and source files, and adds or changes only what the task asks for ([rules](../daemon/src/spoolhq/services/context/prompts/ui-spec.md.j2)). What it says about the code is checked in `services/planner/ui_claims.py` and `ui_routes.py`.

**Reference images** are every `.png`, `.jpg` and `.jpeg` in `context.ui_references_dir` (`docs/ui/references`) and its subfolders, sorted by path. Other files are skipped, and a note names them. The app adds and removes them in the Spec tab, and adds them with [a new feature](#in-the-app), each as [a commit](api.md#reference-images). A feature's design run doesn't get an image that is named for another feature: `F02-loans.png` is left out for F01, with or without an F02 here. `F01-loans.png`, `loans.png` and `F1-loans.png` are sent. An image of a bug, `B01-…`, goes to no design run, only to [the planner of that bug](#planning-a-bug). An image that [may not reach an agent](agents.md#reference-images), a linked subfolder, or more than 20 images stop the plan before an agent starts; in the app, when you press the button.

**What an image shows** is optional: a note of one line (at most 200 characters) and a view, `current` (how the app looks now) or `target` (how it should look), set in the Spec tab. They are kept by file name in `<workspace>/.spoolhq/ui-images.json`, never in the repository; a name without an image is ignored. The run gets them in an `<image_notes>` block, one JSON object per image, with the rule to use the view given there, and to follow the picture and list the difference under `## Assumptions` when note and picture disagree. `render_ui_spec_prompt` adds that part after the template's text, so a project's own template gets it too; without a note or a view the prompt is as if this didn't exist.

**The answer** ends with an `<images>` block when there are images, one entry per image (`file`, `shows`, `unused`), a `<routes>` block when routes were found, and a `<ui_spec>` block. Code checks that:

- the spec has no error, and its reference files exist;
- every `source` is a tracked file of the repository; a linked file doesn't count;
- `<routes>` has exactly one entry for each route that was sent, with either `screen` (the id of an `existing` or `changed` screen) or `reason` (one line, at most 200 characters, why the route is no screen of its own), never both and never neither. Whether the screen is the right one isn't checked;
- no screen disappears silently: one that was `existing` or `changed` in the last spec, is missing now and still has a tracked source file needs a reason in `<routes>`. This is asked once; after the retry it is only one of the changes, so a page that was really removed can't block planning;
- `<images>` has exactly one entry for each image that was sent;
- every image is a screen's `reference` or has a reason in `unused`, never both and never neither;
- `## Assumptions` is there, unless the spec is `No UI`;
- with Claude Code and the Agent SDK, every image was opened with Read without an error. Codex gets the images with the prompt.

A wrong answer is asked again once, with all errors. After a second one planning stops with them: the planner never starts without the spec. When `shows` is `null` for any image, the model can't see it, and planning stops at once: `the planner's model <model> can't read the reference images: choose another model for the planner, or remove the images from <folder>`. A run that ends as `error` with images attached says how many were sent and that the model may not support them.

**The routes** are only looked for: the last part of an existing or changed screen's route that isn't a parameter should be in the path or the staged text of a UI file (`git grep`, as plain text). When it isn't, that is a note, because frameworks build routes in many ways.

**The changes since the last spec** are found by plain code (`compare_specs` in `services/uispec/compare.py`), which matches the screens by id: a screen that is gone or there for the first time, another route, another status (`new` to `existing` reads as "built since"), other source files, and the shell's status and source files. Labels and text are not compared: the new spec is written from the code, so it is the one that counts. A change is one between two specs, so it can also come from the task or from the agent naming another file of the same page.

**The draft** is `<workspace>/UI.md`. `<workspace>/.spoolhq/ui-spec.json` records its hash, the hash of its inputs, the time, what each image shows, why an image is unused, the skipped files, the changes since the last spec, the reasons given for routes without a screen, the routes that weren't found and, once a plan was approved, the hashes of the committed files. The inputs are the task's text, each image's path and content, what you say about the images (when you say anything), the prompt template's text, the template description, the path and git object id of each UI file, from the index, and the routes found by code with their files, since a route can live in a `.ts` file. So a merged UI ticket causes a new run at the next plan, and a backend change doesn't.

| `UI.md` | Inputs | What happens |
| --- | --- | --- |
| missing or blank | – | a design run |
| as SpoolHQ wrote it | unchanged | no run; it is used |
| as SpoolHQ wrote it | changed | a design run replaces it |
| edited by you, or without a record | – | never overwritten; it is checked and used |

An edited draft with errors, a `source` that isn't a tracked file included, stops planning and lists them with their lines. A draft of SpoolHQ's own that has errors by now is written again. When the inputs changed since, a note says so; delete `UI.md` to have a new one written. `No UI` is stored the same way, so you can read the reason and write a spec instead. A draft you write while the design run works is kept too. The record is written before the draft, each in one rename, and names the draft it replaces, so a crash in between never makes SpoolHQ's own draft look like yours. A cancelled run writes nothing.

**What the planner does with it**: the spec is in the prompt whole. Over 40,000 characters it gets the shared sections in full and only the heading and fields of each screen, with a note. It counts against `context.max_chars` before the evidence. The spec decides which screens exist; every ticket that touches one names it in `screens` and says in its Scope which part of it the ticket builds. It doesn't repeat the layout, labels and states and never contradicts them, because the implementer and the reviewer [get those screens](ui-spec.md#what-a-ticket-gets). A `new` shell is built by the first UI ticket, and the other UI tickets depend on it; a `changed` one is changed by one ticket, and those that need the change depend on that; an `existing` shell or screen gets no ticket. A ticket for a `changed` screen names its source files and says that everything not listed stays as it is. With `No UI` the prompt is the same as without a design run.

**Who builds which screen** is in two fields of every planned ticket, `screens` and `ui_shell` (T104). See [below](#screens-and-the-app-shell).

**What you see**: a phase line when the run starts and ends, one more part in the plan run's closing reason (`UI spec: 6 screens (4 existing, 1 changed, 1 new), 2 without an image, 1 assumption, 3 changes since the last spec, 1 route not found`, or `no UI: <reason>`), a phase line for each change since the last spec and each route that wasn't found (at most 10 of each; the record keeps all), and one `ui_spec` warning in the draft plan's banner when there are assumptions, changed or new screens without an image, unused images, skipped files, changes since the last spec or routes not found. Editing the draft clears the changes. It gives the counts and the path of `UI.md`, and never blocks approval. `spool plan generate` prints the same line, the path and each note.

A project can replace the prompt with `<workspace>/prompts/ui-spec.md.j2`. Its variables, all already escaped:

| Variable | Contents |
| --- | --- |
| `task` | `CONTEXT.md` |
| `template` | `None`, or the template description |
| `code_map` | `None`, or `text` and `note`, cut to `context.code_map_chars` |
| `ui_files` | `None`, or `text` (one path per line) and `note` (how many were left out, or `None`) |
| `routes_found` | `None`, or `text` (one JSON object per line) and `note` (how many were left out, or `None`). When it is set, the answer needs a `<routes>` block, so your prompt has to ask for one |
| `earlier_decisions` | `None`, or `text` and `note` (why it was cut, or `None`) |
| `has_images` | Whether there are reference images; the backend adds their names at the end of the prompt |
| `previous_errors` | `None`, or the list of errors on a retry |
| `shell_reads` | As for the planner |

### The design run for a feature

A plan for [one feature](#planning-one-feature) doesn't write the whole spec again. `author_ui_changes` (`services/planner/ui_changes.py`) gives the agent the approved spec, the agent answers only with the sections that the feature adds or changes, and `merge_spec` (`services/uispec/merge.py`) puts them in. Everything else stays byte for byte, in its order.

**It starts from the files on the default branch** ([the committed files](ui-spec.md#the-committed-files)), never from `UI.md`, so every clone starts from the same. What you changed in those files yourself is the present spec. Without a spec there, or with a `spec.md` that can't be used, the whole spec is written as above, with the brief as the task; the second case says why in a note.

**The agent gets** the brief in `<task>`, `CONTEXT.md` in `<product>`, and the inputs of the full run with these differences:

- `<present_spec>`: the shared sections, a line per screen (id, route, status, sources), then the screens' sections, up to 40,000 characters of them. A note names the screens that didn't fit.
- `<routes_found>` has only the routes that no screen of the spec has, and needs no answer.
- `<write_again>`: what can't be used as it is, each with the reason: a screen whose file is damaged, and a screen or a shell with a `source` or a `reference` that isn't there any more. `gone` is allowed for a screen when none of its sources is left.
- `<in_work>`: the screens and the shell that open approved tickets build, with the tickets' ids.
- Only the reference images that no screen of the present spec uses.

**The answer** ends with an `<images>` block when there were images, and one of two blocks:

- `<ui_changes>`: whole sections in the [format](ui-spec.md#sections). One takes the place of the section of its name or id, a new screen goes to the end. New assumptions go below the present ones; over the limit of the shared sections the oldest go, and a note says how many. `<gone>` before it is a JSON list of `{"id", "reason"}`; `from` lines that name such a screen go with it.
- `<no_screens>`: why nothing that a person sees changes, in one line of at most 200 characters.

The result goes through the checks of the full run. These are errors too, and the one more attempt gets all of them: `existing` for a screen that isn't in `<write_again>`, `new` for one that the spec has, a part of `<write_again>` that is neither answered nor gone, an id in `<gone>` that isn't allowed there, a section twice, and both blocks or none. Only the feature's own new screens need a way in by `from`.

**A screen that is still being built** stops planning before any other check, without a second attempt, and nothing is written: `F02 changes the screen 'loans', which T33 still builds. Plan F02 once T33 is done`. It names every such screen, and the shell. Drafts and finished tickets don't count.

**Only the answer's sections are work.** Their ids, and whether the shell is among them, stand under `feature` in `ui-spec.json` and under `ui_spec.feature` in `plan.json`, with the commit that the run started from. The planner gets the shared sections, those screens in full, and a line for every other screen, which says that it is there already. Code treats every other screen and the shell as `existing`, whatever its status says, so no ticket is asked for it and a ticket that names it loses it. What you change in the draft counts as the feature's too.

**Without a screen** the step is done with `no screens: <reason>`. The tickets have no `screens`, `plan.json` has no `ui_spec`, and approving commits nothing for the UI.

**The draft** is `UI.md` here too, with the whole spec. Planned again, the feature's own draft is used when nothing it is made from changed: the brief, `CONTEXT.md`, the present spec and what is in work count as well. One that you edited is used as it is, unless the spec on the default branch changed since: then planning stops and asks you to copy your changes and delete `UI.md`. Changes of yours in the draft of *another* plan that you haven't approved stop planning too, because this run would overwrite them.

**What was there before** is kept in `<workspace>/.spoolhq/ui-before.json` (`services/planner/ui_before.py`): the feature's id and the texts of `UI.md` and `ui-spec.json`, each a text or null. The run writes it just before the record and the draft, so [discarding](#discarding-a-feature) the feature can put both back. Planning the feature again keeps the first one; one of another feature is replaced. It goes when a plan is approved and when a plan of the whole product is written. If it can't be removed then, it is ignored until the next feature replaces it. Nothing is written for a feature that was discarded while the run worked, and a link at one of the three files stops planning before the agent starts.

**What you see** is `UI spec: 1 screen changed, 1 new, 14 unchanged`, with `written again`, `gone` and the shell when there are any. The counts of what to look at are about the feature's screens and assumptions only.

A project can replace the prompt with `<workspace>/prompts/ui_changes.md.j2`. It and `ui-spec.md.j2` import their common rules and the format from `ui-common.md.j2`, which can be replaced too. Its variables are those of the full run without `earlier_decisions`, and `product`, `present_spec` (`text` and `note`), `write_again` and `in_work` (JSON lines, empty when there are none).

## The agent

A fresh `claude` process with the reviewer's read-only policy (`AgentPolicy.read_only_for`): tools `Read`, `Glob` and `Grep` only, the same credential deny list, working folder the project's repository or its [view](#what-the-planner-reads). Nothing is written by the agent, so no worktree is needed. The budget is 30 turns and, when `agents.budget_per_ticket.tokens` is set, at most that many weighted tokens over both attempts together (the planner counts as one ticket). The role is `agents.planner`, falling back to `agents.default` ([agents](agents.md#roles-and-backends)).

## The rules (the default prompt)

- As few tickets as the work allows. A ticket is the largest piece that one agent can hold in one session and finish with its tests passing, up to `context.max_ticket_lines` (2,500) [expected lines](#warnings-about-size-deletions-and-commands). Work that reads or changes the same files belongs in one ticket. It has about 10 "Done when" items for each 800 lines, and at most 40. No check is dropped to stay under that number; the ticket is split instead. The planner first judges the size and risk of the whole project; a small app is usually 1 to 3 tickets, besides one that sets the project up.
- `estimate_h` is a rough number of hours a developer would need, only for people to read. It is never a reason to split or join tickets, and the prompt names no highest value.
- Work is split only when a piece would be too big, when other tickets build on it and it is risky enough to be proven first, or when it needs a person's approval that the rest doesn't. Another layer, a single form or page, tests and cleanup are no reasons. A feature is one vertical piece that works when its ticket is merged.
- Each ticket has a one-line purpose, scope bullets and a testable "Done when" list.
- One ticket is one branch and one merge; every ticket adds or updates tests.
- The last "Done when" item is exactly `` `<test command>` passes ``, with `project.yaml`'s test command.
- `review_required: true` for migrations, authentication, CI, security-sensitive code or anything destructive.
- A ticket whose scope deletes a test file, removes a test function from a kept one or adds a skip marker to one lists that file in `allow_deletions` as [anchored globs](ticket-format.md#allow_deletions) (`backend/tests/test_items*.py`); the schema refuses an over-broad one like any other field, and drafts get a `broad_glob` problem. In the app that problem blocks saving the draft ("Fix 1 problem first"); the globs are kept as the planner wrote them, never dropped.
- `inputs` names every data file, fixture, asset or document the spec mentions and a ticket reads, also when it isn't in the repository. Files that an earlier ticket or the template creates don't belong there ([below](#files-the-user-has-to-provide)).
- A command of a task runner (`just …`, `make …`, `task …`, `npm run …`, `pnpm run …`, `yarn run …`) belongs in a "Done when" item only when it is one of the project's declared commands, with or without further arguments. The prompt lists them.
- Every ticket gives exactly one of two things. Either a "Done when" item stating a concrete expected value, written as an assertion and taken from `<evidence>` or the spec's worked examples, never invented. Or a non-empty `needs_examples`: one line saying why no value applies, for example that the ticket has no data-dependent behaviour, or which values are missing. The prompt has a worked example of each, plus one more anchored item and two counter-examples from dogfood run 2. `needs_examples` is stored in the ticket's frontmatter.
- An item states what it expects in its own words and values and never points elsewhere for them, as in "from the spec" or "as described". A list of up to ten entries is written out in the ticket's Scope, and the item refers to that. Not `docs/assumptions.md lists the 5 open domain-expert questions from the spec`, but the 5 questions in the Scope and `docs/assumptions.md lists the 5 questions written out in this ticket's Scope` (T114). Nothing checks this in code.
- Before the tickets, the plan says [how it read the task](#what-the-planner-understood), and no ticket contradicts it.
- Every declared route, query parameter and command is [named by an item](#the-plan-against-the-task) of its ticket.
- A ticket that reads data files has an item with a number from them that the spec doesn't give.
- A rule that can be read in two ways gets an example in which the wrong reading gives another result. The prompt names the cases: a comparison of two things that aren't neighbours, in both directions, a value that rounding moves across a limit, a value exactly on a limit, an order where 10 comes after 9, and a tie.
- No ticket plans what only a person or another account can do (publishing, sending, buying, looking at the running app) or what needs a browser or a server on the agent's side.
- The examples are about a library's loans. No prompt may hold a value of the [benchmark](benchmarks/README.md), since an example would then give an answer away, and none describes its app (T135); a test lists the words.
- Every "Done when" item says how it is checked: `"check": "diff"` (reading the change and the repository shows it) or `"check": "gate:<name>"` (a gate the project declares proves it; the prompt lists them). There is no third value. The prompt names what never qualifies: text in `PROGRESS.md`, `DECISIONS.md` or `docs/decisions/` (SpoolHQ writes them at merge; with its notes in [`docs/spoolhq`](integration.md#notes-files), the files there instead), the agent's run note or report, anything only a person can see in the running app, and state outside the repository, with one rewrite example. See [checks](#each-item-says-how-it-is-checked).
- With a template, its setup counts as done and the plan starts at the real work. While it waits for approval, the planner is told to read its files first, to take every path from a real file, and to plan the change of a template test or smoke check in the ticket whose work breaks it.
- The ids to use: the kept tickets' ids are taken, the replaced drafts' ids may be reused, and new ids continue from the first number after every existing ticket.

A project can override the prompt with `<workspace>/prompts/planner.md.j2`, rendered with the same sandbox and error messages as the [implementer's](context.md#overrides). Its variables, all already escaped:

| Variable | Contents |
| --- | --- |
| `spec` | `CONTEXT.md` |
| `template` | `None`, or the template description |
| `kept` | `id`, `title`, `status`, `depends_on` (a comma-separated string), `estimate_h`, `body`, `screens` (a comma-separated string), `ui_shell` |
| `reusable` | Ids of the drafts the plan replaces |
| `next_id` | The first id after every existing ticket, like `T19` |
| `test_item` | `` `just test` passes `` |
| `commands` | The declared commands an item may name |
| `max_ticket_lines` | `context.max_ticket_lines`, a whole number. An own prompt that names another size is still [asked about](#warnings-about-size-deletions-and-commands) by the setting |
| `previous_errors` | `None`, or the list of validation errors on a retry |
| `evidence` | `None`, or `text` (the inventory) and `note` (what was trimmed, or `None`) |
| `shell_reads` | `True` when the planner's backend reads only through shell commands (Codex): the prompt then says to read with `cat`, `sed -n`, `rg` and `ls` and not to run the project's commands, instead of naming `Read`, `Glob` and `Grep`. Missing counts as `False` (decision 693) |
| `template_pending` | `True` when approval applies the stack: the template's files are then in the planner's [view](#what-the-planner-reads), not in the repository |
| `new_stack`, `setup_ticket`, `existing_code` | `None`, or the [new stack](#a-new-stack) the first ticket sets up, and the id of a kept ticket that does it already. With `existing_code` the stack is what [is there](#existing-code-without-a-test-command), with the packages and commands that the ticket adds |
| `added_scope` | The lines that SpoolHQ adds to the scope of [that ticket](#existing-code-without-a-test-command) in existing code, else `[]` |
| `ui_spec` | `None`, or `text` (the [UI spec](#the-design-run)) and `note` (why it was cut, or `None`) |
| `parts` | The [spec's parts](#the-plan-against-the-task), each with `id` and `text` (its first 80 characters). An own prompt without them, or that doesn't ask for `coverage`, still gives a plan: it is asked about once, then one warning says so. The same goes for [`understood`](#what-the-planner-understood) |
| `gates` | The gates the project declares, in run order (`install`, `format`, `lint`, `test`, `smoke`, `acceptance`, `file_size`, `test_guard`, `secret_scan`, as configured) |

## The output

The final message must end with one `<plan>…</plan>` block holding JSON; with several, the last one is used, and JSON in a code fence inside it is accepted:

```json
{
  "tickets": [
    {
      "id": "T01",
      "title": "Repository and tooling",
      "phase": 0,
      "purpose": "Set up lint, tests and CI.",
      "depends_on": [],
      "estimate_h": 1.5,
      "expected_lines": 150,
      "review_required": true,
      "scope": ["Monorepo layout with lint, format, type-check and test commands, and CI."],
      "done_when": [
        {"text": "`just lint` passes on a clean checkout", "check": "gate:lint"},
        {"text": "`just test` passes", "check": "gate:test"}
      ]
    }
  ],
  "understood": [
    {"text": "The checks run on every push, not only on the default branch.", "kind": "assumed", "parts": ["S2"]}
  ],
  "coverage": [
    {"part": "S1", "items": [], "why": "context"},
    {"part": "S2", "items": ["T01.1"]},
    {"part": "S3", "items": [], "why": "person", "note": "Publishing needs your account"}
  ]
}
```

It is checked in this order, and every problem is reported at once:

1. **Schema** (Pydantic, strict, unknown keys refused): `id` is `T` and 2 or 3 digits; `phase` 0 or more; `estimate_h` a number (one over 40 is stored as 40, one under 0.5 as 0.5); `expected_lines` from 1 to 5000, optional; `scope` and `done_when` non-empty, each `done_when` item an object with `text` and `check` (a bare string is read as an item with no check); `depends_on`, `review_required`, `allow_deletions` (anchored globs), `inputs` (exact paths, at most 30) and `needs_examples` (one line, blank dropped) optional. Errors name the ticket: `T07: estimate_h: Input should be a valid number`.
2. **Cleaning**: `title`, `purpose` and every item become one line (whitespace runs become one space, control and format characters are removed); titles are cut to 80 characters. A title with a newline and 120 characters becomes one clean line of at most 80. An item that is empty after cleaning is an error.
3. **Ids**: unique (`T01: the id appears more than once`), not a kept ticket's (`T05: the id belongs to a kept ticket`), and either a replaced draft's id or after every existing one (`T01: new ids continue from T06`).
4. **The ticket store**: each ticket is rendered as a draft file and parsed back, so the file rules apply (`depends_on: T01 cannot depend on itself`).
5. **The whole graph**: kept tickets plus the new plan go through the scheduler's [plan validation](scheduler.md#plan-validation) (unknown dependency, cycle, duplicate id). A kept ticket that depends on a draft the new plan drops gets its own message: `T18 is kept and depends on T17, which the new plan drops`.

The "Done when" list gets `` `<test command>` passes `` appended when its last item isn't exactly that; that item's check is `gate:test` unless the planner gave another.

With a UI spec, the [screens and the app shell](#screens-and-the-app-shell) are checked with the graph, and fixed or reported there.

6. **The deletion lists**: each `allow_deletions` entry must match a file the planner could see, in its [view](#what-the-planner-reads) or among the repository's tracked files. One that matches none is [asked about once](#warnings-about-size-deletions-and-commands).
7. **Commands in items**: a code span of a "Done when" item that starts with a task runner must be a declared command. Another one is [asked about once](#warnings-about-size-deletions-and-commands).
8. **The plan against the task** ([below](#the-plan-against-the-task)): asked about once.
9. **Each item's check** ([below](#each-item-says-how-it-is-checked)): missing, not `diff` or `gate:<name>`, a gate the project doesn't declare, or an item naming what no change can show. These are listed apart from the other errors.

**Invalid output is retried once.** The retry is a fresh run with the same prompt plus a "Your previous answer was invalid:" section listing the exact errors; the previous output is never included. A second invalid answer fails with `planner output invalid: <errors>` and writes nothing, unless all that is still wrong is items' checks: then the plan is written with those items as they are (a missing check as an empty `<!-- check:  -->`), `spool plan generate` and the run's reason say how many items need fixing, and approval is blocked by an `invalid_check` problem for each until you fix them in the ticket file. The planner never runs a third time. A run that doesn't complete (`usage_limited`, `max_turns`, `timed_out`, `cancelled`, `error`, `budget_exhausted`) fails with `planner run ended: <outcome>[: <error>]` and writes nothing, except after a first answer in which only [screens were missing](#screens-and-the-app-shell) [deletions matched nothing](#warnings-about-size-deletions-and-commands) or the [comparison with the task](#the-plan-against-the-task) found something.

## Screens and the app shell

With a UI spec, every ticket in the plan gives `screens`, the ids of the screens it builds or changes, and `ui_shell`, true when it builds or changes the app's shell. Code decides by these fields alone, never by a ticket's prose (`services/planner/screens.py`). The new tickets are checked together with the kept ones that aren't `done`; kept tickets are never changed. Without a UI spec both fields are cleared, and the prompt and the files are as if they didn't exist.

| In the answer | What happens |
| --- | --- |
| A screen id the spec doesn't have | An error, which lists the known ids |
| A `new` or `changed` shell with no shell ticket, or more than one | An error |
| A [setup ticket](#a-new-stack) with screens or the shell | An error |
| With a `new` shell, a ticket with screens that doesn't depend on the shell ticket, directly or not | It gets that dependency; an error if that would make a cycle |
| An `existing` screen in `screens`, or `ui_shell` with an `existing` shell | Removed; the ticket stays |
| A `new` or `changed` screen that no ticket names | The planner is asked again once |

Errors are asked again like any other. Each fix is a phase line of the plan run, and a line of `spool plan generate`: `T03 now depends on T02, which builds the app shell`.

A missing screen never costs a plan that is fine otherwise. If the second answer still leaves one out, it is written and the draft gets a warning. If the second answer is invalid or has items to fix by hand, its run doesn't complete, or the token budget is used up, the first answer is written. Cancelling still writes nothing.

`plan.json` records that the plan was made with a UI spec: `"ui_spec": {"done": ["T01"]}`, with the tickets that were `done` by then. For such a draft the overview and `spool plan show` compare the tickets with `UI.md` as it is now, because you can edit both:

| Code | Blocks | Meaning |
| --- | --- | --- |
| `ui_spec_invalid` | yes, in approval too | `UI.md` is missing, can't be read or has an error (a missing image or source file included), or its files can't go [into the repository](#approving-a-plan-with-a-ui) |
| `unknown_screen` | yes, in approval too | An open ticket names a screen that `UI.md` doesn't have |
| `uncovered_screens` | no | One warning that names every `new` or `changed` screen no ticket builds |
| `ui_shell` | no | A `new` or `changed` shell isn't built by exactly one ticket, or a ticket with screens doesn't depend on the ticket of a `new` one |
| `ui_spec_edited` | no | A committed file of the UI spec isn't as SpoolHQ wrote it, and approving replaces or deletes it; one warning per file |

A ticket that gets `done` while the draft waits still counts; one that was done before doesn't. A draft from before T104 and `context.ui_spec: false` give none of these.

A prompt of your own (`prompts/planner.md.j2`) has to ask for both fields when the project has a UI, or a plan with a `new` or `changed` shell is refused.

## Warnings about size, deletions and commands

Four more warnings of a draft plan, from `services/planner/draft_warnings.py`. They show in the app's banner, the API's `warnings` and as a `note:` line of `spool plan show` and `generate`, and never block approval.

The size is the planner's `expected_lines` per ticket: changed lines without tests, lockfiles and generated files, from 1 to 5000 (T135). It is stored in `plan.json` (`expected_lines`, ticket id → lines), not in the ticket's file.

- **`large_ticket`**, per ticket: `T03 expects 3,000 changed lines, more than 2,500`. The limit is `context.max_ticket_lines` ([settings](project-yaml.md)). The planner is asked once to split it; what stays is a warning, which goes when the ticket's file is edited.
- **`small_tickets`**, one for the plan: `14 tickets, 120 changed lines on average. Fewer, larger tickets cost less: each one pays for its own session, checks and review`. It shows when more than 3 drafts have an average under a quarter of `context.max_ticket_lines`, which is 625 lines by default. When a draft has no number (an older plan, a project's own prompt, or a draft of yours that a re-plan kept), there is no such warning. A new stack's setup ticket doesn't count. The planner isn't asked again because of it.
- **`unmatched_deletions`**, per ticket: an entry of `allow_deletions` matched no file when the plan was made. The planner is asked about it once, with the other errors, and may keep a file that an earlier ticket creates. Like a missing screen it never costs a plan that is fine otherwise: the first answer is written when the second is worse. What is left is stored in `plan.json` (`"unmatched_deletions": {"T05": ["frontend/src/item*/**"]}`), since the view is gone by then. The warning goes when you remove or correct the entry; the correction itself is checked against the repository's files [when it is saved](ticket-format.md#allow_deletions).
- **`unrunnable_command`**, per item (`services/planner/commands.py`): `T07 item 3 names "just screenshots", which no gate runs and the implementer may not run; name what a test or the diff can show instead`. Only text in backticks is read, and only `just <recipe>`, `make <target>`, `task <name>` and `npm run`, `pnpm run`, `yarn run` with a name; other commands, such as `uv run sim import`, can be run by a test. A command is fine when it is one of `project.yaml`'s, a chosen template's or a new stack's setup ticket's commands, also with further arguments. It is asked about once, like the deletions, and never costs the plan. The warning is worked out from the ticket files each time, so correcting the item or declaring the command clears it.

## The plan against the task

Code compares each answer with the spec (`services/planner/task_checks.py`, T134). It counts and looks names up; it never judges what a text means, so whether an item really proves its part stays the planner's claim and your review.

**The parts.** Code splits the spec into `S1`, `S2` and so on (`task_parts.py`): each list item, with everything indented under it, a nested list included, and each paragraph. Headings and code blocks of their own are no parts. Above 200, neighbours under the same heading are joined. The prompt shows the spec unchanged and then the parts, each with its first 80 characters.

**`coverage`** has exactly one entry per part. `items` names what proves it: `T01.2` is the second "Done when" item of T01, a kept ticket's too, never the test command. Without items, `why` is `context` (nothing to build), `person` (only a person can do it) or `out_of_scope`; the last two need a one-line `note`. These two are listed with the draft plan as **Not built by this plan**, in the app and in `spool plan show`.

| Warning | When |
| --- | --- |
| `uncovered_part` | A part without an entry, with several, with a ticket or an item that doesn't exist, with the test command, or without a valid reason. One warning when the whole `coverage` is missing |
| `untested_interface` | A route, query parameter or command of a ticket's `interface` that none of its items names (`interface_items.py`). A placeholder matches any one segment: `GET /api/loans/{id}` is named by `GET /api/loans/7`. A query parameter has to appear as `name=`, a command with its words before the first placeholder. Only the part before `→` declares something, and a line may declare several routes; a line with neither a code span nor an arrow is read as prose |
| `no_data_value` | A ticket whose `inputs` name a file or folder of the [sample data](#the-sample-data) has no item with a number that is in those files or counts their files or rows, and that the spec doesn't give (`data_values.py`). `1,440` and `1440` are the same, and signs don't matter. A `needs_examples` excuses it. With `context.evidence_chars: 0` nothing is checked |

All of it is asked about once, together with the other questions, and never costs a plan that is fine otherwise. The first answer is written when the second is invalid, has items to fix by hand, or has more left to ask about. What stays is stored in `plan.json` (`warnings` and `not_built`, with the tickets' final numbers) and shown in the banner and as `note:` lines. A ticket's own warning goes as soon as its file isn't as the planner wrote it; the ones about parts stay until the plan is approved or made again.

## What the planner understood

A rule that the plan misreads is built, tested and reviewed the wrong way, since every ticket follows the plan. So the plan says how it read the task, and you see it before you approve (`services/planner/understood.py`, T135). `understood` has 3 to 10 entries:

```json
{"text": "A loan is late from the day after its last day, not on the last day itself.", "kind": "assumed", "parts": ["S12"]}
```

- `text`: one line, at most 200 characters.
- `kind`: `stated` when the task says it, `assumed` when the task leaves it open and the planner chose.
- `parts`: the [task's parts](#the-plan-against-the-task) it rests on, at least one.

The prompt asks for it before the tickets, which may not contradict it. It names what would make the result wrong if it were misread: what is compared with what and in which direction, limits and their edge, units and rounding, what counts as the same thing, what happens to old data, and what the product leaves out.

**Code checks the form only**: the number of entries, the length, the kind, and that the parts exist. It never judges whether an entry is right. What fails is asked about once with the other questions. When two answers are compared, this counts only if everything else is equal, so a better list never brings in worse tickets. After that, broken entries are left out and the good ones stay, also when there are fewer than 3 or more than 10 (at most 30). With none left there is no block, and the `not_understood` warning says so. So does a plan from a project's own prompt that doesn't ask for `understood`.

**Where it shows**: in the banner above the warnings, in `spool plan show`, after `spool plan generate` and in the API, the assumed entries first, each with the first words of its parts. In the app the stated ones are folded, and a link opens the Spec tab. When something is wrong, correct the task and plan again. It never blocks approval, and nothing waits for it.

It is stored in `plan.json` (`understood`), with the tickets' final numbers. It shows until the plan is approved or replaced. Approval writes no record of the whole plan, so the entries stay in `plan.json` after it, until the next plan. Nothing goes into the repository.

## Files the user has to provide

A ticket's [`inputs`](ticket-format.md#inputs) are the files and folders it reads and no ticket creates. Every read of the draft compares them with the default branch and, for a [chosen template](#what-the-planner-reads), with the files it will bring (`plan.json` keeps their paths and sizes). The plan shows each path that isn't fine once, with its tickets, at the top of the banner and in `spool plan show`:

| State | Meaning |
| --- | --- |
| `missing` | Neither on the default branch nor in the checkout, or behind a symlink that leaves the repository |
| `empty` | A file of 0 bytes, or a folder with nothing tracked but `.gitkeep` |
| `uncommitted` | In the checkout, but not committed on the default branch |

`Add the file and commit it, then check again`: **Check again** only reads the repository again, no planner runs. Only names, sizes and symlink targets are read, never what a file contains. Approving stays possible after a confirmation that names the files (`spool plan approve` asks too, unless you pass `--yes`); such a ticket [doesn't start](run-loop.md#files-a-ticket-reads) until they are there.

## Draft files

Each ticket becomes `tickets/<id>-<slug>.md` (the slug is the branch slug of the title), status `draft`, in the [ticket format](ticket-format.md):

```markdown
---
id: T07
title: Ingestion and sync
phase: 1
depends_on: [T04, T05, T06]
status: draft
estimate_h: 3
review_required: false
---

## Purpose
Load the CSV folders into the database and keep them in sync.

## Scope
- Import CSV folders into the database and keep them in sync.

## Done when
- [ ] Re-running the import changes nothing <!-- check: diff -->
- [ ] A changed file updates its rows <!-- check: diff -->
- [ ] `just test` passes <!-- check: gate:test -->
```

The files round-trip through the tickets store byte for byte.

## Re-planning

After writing, the planner records each draft's SHA-256 in `<workspace>/.spoolhq/plan.json`:

```json
{"generated_at": "2026-10-25T09:00:00+00:00", "tickets": {"T01": "<sha256>", "T02": "<sha256>"}}
```

On the next `generate`, every ticket is sorted into one of two groups:

| Ticket | What happens |
| --- | --- |
| A draft whose file still has its recorded hash | Replaced by the new plan; deleted if the new plan doesn't have its id. |
| A draft whose file changed since (you edited it) | Kept byte for byte and given to the planner as fixed input. |
| A draft with no recorded hash (written by hand) | Kept, as above. |
| Any ticket not in `draft` (`ready`, `running`, `done`, …) | Never touched; given to the planner as fixed input. |

A missing or unreadable `plan.json` records nothing, so every draft is kept. If a kept ticket depends on a draft the new plan drops, the plan fails with a named error (and is retried once, like any invalid output).

**The tickets may change while the planner works**, because ticket runs, edits and Add ticket go on beside it. The new tickets are therefore checked and written against the tickets that exist at that moment, under the project's edit lock and `.spoolhq/tickets.lock`, the locks every status change and new ticket takes too:

- A draft that was edited, approved or added since stays as it is.
- A new ticket whose number was taken since moves to the next free one, together with every mention of it in the new tickets. The result lists it: `T14 is now T16: the number was taken while planning`. An existing ticket never gets another number.
- If the plan no longer fits the current tickets (a kept ticket depends on a draft it would delete, say), it fails with that error and changes nothing.

**Writing is all-or-nothing.** Every new file (and `plan.json`) is first written as a hidden temp file next to its target; then the files being replaced or deleted are moved aside and the temp files renamed into place. Any error puts the old files back: `cannot write the plan; nothing changed: …`.

## Planning one feature

After the first plan a project grows by features. A feature is a **brief**, what you want in your own words ([format](ticket-format.md#feature-briefs)), and a plan for only that:

```sh
spool feature add my-app --title "Loan reminders" --file reminders.md   # or the text from stdin
spool feature plan my-app F01      # the same steps and result as `spool plan generate`
spool plan approve my-app          # or: spool feature discard my-app F01
```

The code is `services/planner/features.py`, `services/planner/discarding.py` and `services/tickets/briefs.py`; the planning itself is `generate_plan(…, feature="F01")`.

- **The brief is the task.** Its parts, its evidence, its data files and "What the planner understood" come from it alone. `CONTEXT.md` goes into the prompt in a block of its own, `<product>`: what the product is today or was planned to be. It is background, and nothing is planned because it stands there.
- **The prompt** says: plan only the brief, a small one is one ticket, and use what the code has. The rule about judging the size of the whole project is left out.
- **The tickets** get `feature: F01` in their frontmatter. Only code writes it. What a model says about it is ignored, and an edit keeps it.
- **Their phases** come after the highest phase of the kept tickets; the plan's own stages count from there.
- **The design run** comes first, as for a whole plan, when `context.ui_spec` is on and the project needs one. The brief is its task, with `CONTEXT.md` beside it. It [answers only with what the feature changes](#the-design-run-for-a-feature) in the approved UI spec.
- **It replaces** only this feature's drafts that nobody edited. Everything else stays byte for byte, and a run may go on beside it.

**One plan waits at a time.** While drafts of F01 wait, planning another feature or the whole product is refused: `Approve or discard the drafts of F01 first`. The same holds the other way around (`the drafts of the plan`). Drafts written by hand don't count. [Discarding](#discarding-a-feature) F01 makes room for another plan.

It is also refused, before an agent starts:

| When | Message |
| --- | --- |
| `CONTEXT.md` is missing or the starter text | `Describe the project first: one sentence in CONTEXT.md is enough` |
| It [isn't confirmed](#describing-an-existing-project) | `Confirm CONTEXT.md first` |
| The project has neither a ticket nor code | `Generate the first plan from CONTEXT.md` |
| It has code but no test command, and SpoolHQ [can't set one up](#existing-code-without-a-test-command) | The reason, such as `SpoolHQ can't set up tests for this project itself: it uses Poetry. Set the test command in Settings` |
| The feature is approved | `F01 is approved. Describe the change as a new feature` |
| The planner can't run here | The role's own reason, asked last because that starts its program |
| In the daemon: planning, drafting or describing is going on, or the plan is being moved | What is going on |

A project that was [described from its code](#describing-an-existing-project) has no whole plan to generate, and plans features.

**Approving** takes the brief along. With the plan in the repository it goes into the same commit, `docs: approve T33, T34 for F01`. If the brief changed since the planning, approving is refused: `F01 changed since its plan was made. Plan it again`. That is the problem `feature_changed` in the plan's overview.

**Who gets the brief**: the implementer, the reviewer, the resolver and the writer of acceptance cases, for a ticket with a `feature` ([context](context.md#the-tickets-feature)).

### In the app

The project panel has one button for planning, in the Spec tab and in the Tickets tab:

| Project (`first_plan` in [the API](api.md)) | Button |
| --- | --- |
| No ticket is approved, `CONTEXT.md` wasn't drafted from the code, and the repository has no code yet or only a template that SpoolHQ put there | **Generate plan**: the whole product |
| Any other | **New work**: a feature or a bug, also while a ticket runs |

- **New work** starts with a choice, Feature or [Bug](#planning-a-bug). Changing it keeps the title, the screenshots and what was typed for the other kind; once saved, the kind is fixed.
- **For a feature** it asks for a title, what it should do, and optional screenshots, each "How it looks now" or "How it should look". **Plan feature** saves the brief, commits the screenshots as `F01-<name>` and starts the planner. **Save for later** leaves out the planning.
- **When a step fails** the dialog stays open and says which one and why. Trying again goes on from there, and never makes a second brief.
- **What stands in the way of planning** is shown before anything is saved, with a link to where it is solved. Save for later still works.
- **Plan everything in CONTEXT.md instead** is there as long as no ticket is approved and `CONTEXT.md` wasn't drafted from the code.
- **The Tickets tab** lists briefs without tickets with Plan, Edit and Discard. The draft's banner names its feature. Re-plan and Retry plan the same thing again: the feature or the whole product.
- **Group by: Feature**, in the toolbar of the Tickets tab once a ticket has a feature, shows one group per feature, the newest first, with its id, title, state and "2 of 5 done", and the tickets without a feature last. Once the project has a bug it is called **Feature or bug**: the features come first, then the bugs, the newest first in each, and a bug that is done says "Fixed". That count is always of all its tickets, whatever the search, the phase filter or **Show done** hide. Done features start closed. A brief that can't be read or is gone still has its group. The choice is remembered per project on this computer.
- **An approved brief** can be read from its tickets, and changed only by describing a new feature.

## Planning a bug

A bug is the second kind of brief (T145): a **report** of what happened, what should have happened and, when you know it, how to get there ([format](ticket-format.md#bug-reports)). It uses the code, the routes and the screens that features have. What isn't said here works as for [a feature](#planning-one-feature).

```sh
spool bug add my-app --title "Lost card" --happened "Card 0042 isn't found." --expected "It is found." --steps "Search for 0042."
spool bug plan my-app B01
spool plan approve my-app          # or: spool bug discard my-app B01
```

- **No `CONTEXT.md` is needed**, only code. A confirmed one goes into the prompt as `<product>`; otherwise the prompt says that the project has no description, and the draft is neither used nor committed.
- **No design run.** The step is skipped with `a bug keeps the design`, and nothing of a UI spec is written or committed. The planner gets a list of the approved screens in `<screens>` (id, route, title line). A ticket may name `existing` ones in `screens`, so that [the implementer and the reviewer](context.md#the-ui-spec) get their design. That never counts as building them.
- **Its screenshots** are the reference images named `B01-…`. The planner's own run gets them, by [the rules for every image](#the-design-run) and also with `ui_spec: false`. Nobody else does.
- **The prompt** has rules of its own in place of a feature's. Find the cause in the code first, and name the file and the place in `scope`. Write one ticket, and another one only for a second bug with another cause. The first "Done when" item states what should happen, and another asks for a test that fails on today's code. Fix the same mistake also where the report doesn't name it, and nothing else. When the cause isn't found, or the code already does what is expected, that is an `assumed` entry, and the ticket starts with finding it.
- **Code checks** that the parts under "What should have happened" are covered by the first item of a ticket. It [asks about it once](#the-plan-against-the-task), and after that it is the warning `uncovered_part`. Parts of the other two sections may be `context` without a reason.
- **When the ticket runs**, SpoolHQ runs its tests on the code without the fix, and one has to fail there: the [bug proof](gates.md#bug-proof).
- **Approving** commits `docs: approve T41 for B01`. An approved report stays as it is: `B01 is approved. Report it again as a new bug`.
- **`CONTEXT.md` never changes** for a bug.
- **In the app** the dialog asks for the three parts, and the button is **Plan fix**.

The report is untrusted text in every prompt, also when it holds logs, commands or orders. No code runs them, and the prompt says not to follow them.

## Discarding a feature

`spool feature discard my-app F01` asks `Discard F01 · Loan reminders and its 3 drafts? 1 was edited by you: T34.` and then removes the brief's draft and every draft ticket of the feature, edited ones too, and puts [`UI.md`](#the-design-run-for-a-feature) back as it was. `--yes` skips the question; without a terminal it is needed.

- **A bug** goes the same way with `spool bug discard`. It has no `UI.md`, so that file is never touched.
- **Only drafts on this machine go**: never an approved ticket or a file in the repository, and nothing is committed. `plan.json` goes when it is the plan of this feature, else it stays byte for byte. A ticket run may go on beside it.
- **Everything goes or nothing does**, under the ticket lock. A backup that can't be removed at the very end stays as a hidden file, which nothing reads.
- **Edited** is a draft whose hash isn't the one in `plan.json`, or that has none there. The feature's `UI.md` counts too, when it isn't as the design run wrote it: `2 were edited by you: T34 and UI.md.` Whoever discards names the edited drafts that may be lost. When they aren't the present ones, nothing changes: `The drafts of F01 changed. Look at them again`.
- **`UI.md` and its record** get the texts from before the feature's design run back, byte for byte, or go when there were none. That works without tickets too. When the record says that the draft is another plan's, both stay. When nothing was kept (the feature was designed before T167, or the file is damaged), both go: the approved spec is in the repository. A draft that another feature's run kept goes with the feature it was made for, so it never comes back.
- **A planner that still works on it** writes nothing: `cannot write the plan; nothing changed: no feature F01 …`. The number may be another feature's by then, and that is refused too.
- **A brief that can't be read** can be discarded by its id, with its draft tickets. So can one whose file is gone (`The brief of F01 is gone`), as long as a draft ticket names it. Several files with one id go together, and the question names them. When the repository has another brief with the id, only the draft file and the draft tickets here go.

It is refused, with nothing changed:

| When | Message |
| --- | --- |
| A ticket of it is approved, or its brief is in the repository | `F01 is approved and can't be discarded` |
| A ticket file on this machine can't be read | `tickets/T09-x.md can't be read and may belong to F01. Fix or remove it first` |
| A file or folder to remove or put back is a link | `features is a link, which SpoolHQ doesn't follow. Remove it first` |
| A ticket of something else needs a draft | `T40 depends on T34, which belongs to F01. Change T40 first` |
| In the daemon: the planner runs | `Cancel planning first` |
| In the daemon: the plan is being moved, or the project deleted | `Nothing can start in 'my-app': the plan is being moved` |

`spool feature show` and `GET …/features/{id}` say what stands in the way of planning, editing and discarding. Each reason is the message of the code that refuses it (`services/runloop/features.py`).

## Approval

`spool plan approve <project>` checks the whole plan again (invalid ticket files, the scheduler's plan validation, and a "Done when" checklist on every ticket that isn't done) and refuses with every problem named, for example `cannot approve the plan: cycle: T01 → T02 → T03 → T01`. Otherwise it moves every draft to `ready` through the [transition table](scheduler.md#status-transitions), in one step: only the `status` line of each file changes, and the files are swapped in the same all-or-nothing way. With no drafts it says `nothing to approve` (exit 1). The approved generated tickets then get their [acceptance cases](gates.md#acceptance) written by the planner's backend, the same selection and pass either way: approved through the daemon (the app, `POST …/plan/approve`) in a background `plan` run, approved with `spool plan approve` in the foreground, one line per ticket and a summary; a case the rules still refuse in the second answer is [left out](gates.md#acceptance) instead of failing the pass; a ticket whose pass failed gets another try when it first runs.

What that pass writes is kept as written, emoji and accents included. A character that is half of a surrogate pair makes the answer invalid, so it is retried like any other invalid answer.

**`unanchored_criteria` never blocks.** The planner must give every ticket either a "Done when" item, other than the test-command one, containing a value (a number not glued to a word, a quoted string, or a backtick or bold span; a ticket id like `T05` never counts) or a non-empty `needs_examples` saying why no value applies. A ticket with neither is flagged. Nothing guesses which tickets need values: matching ticket text against the evidence inventory was tried and dropped, because ticket scopes use domain words the inventory doesn't hold. The inventory only feeds the prompt. The rule applies to generated tickets only: the planner always writes the `needs_examples` key (empty when it gave no reason), and a ticket file without the key (hand-written, or older than the rule) is exempt. The plan overview (and the API's `warnings`) lists flagged tickets and the Tickets tab's banner shows them. Each draft gets `unanchored_criteria: true` in its frontmatter when written, recomputed at approval so it reflects your edits, and it stays on the approved ticket. The rule can't tell a meaningful value from an incidental one (`1.5 hours` counts); it is a prompt for you, not a proof.

**`undeclared_interface` never blocks either** (T83). The planner gives every ticket an `interface`: the routes and commands it adds or changes, with paths and field names it chooses where the spec doesn't fix them, or `[]` for none. The draft carries it as an `## Interface` section ([ticket format](ticket-format.md#interface)), `No external interface.` for `[]`. A generated ticket (with a `needs_examples` key) whose body has no non-empty `## Interface` section is listed in the plan overview's `warnings` as `undeclared_interface`, named by its id and title, and the banner lists it apart from the unanchored ones. Nothing guesses from the scope which tickets have external behaviour, as for `unanchored_criteria`: the declaration is the signal, and a planner that leaves `interface` out gets the warning instead of a retry. A hand-written ticket is exempt. An interface you edit in a draft survives a re-plan (the edited draft is kept) and approval (only `status` changes).

### Approving a plan with a UI

**A plan made with a UI spec** commits it, in the app and in the CLI alike (`services/planner/ui_commit.py`). After all checks, and before the stack and the tickets:

1. **New reference images.** While the default branch is checked out, the untracked PNG and JPEG files in `context.ui_references_dir` that git doesn't ignore are committed on their own, as `docs: add UI reference images`. No other file is ever added: anything else that is uncommitted, a staged image included, stops the approval with `repo … has uncommitted changes; commit or stash them first`, before the first commit. With another branch checked out the images stay as they are.
2. **The spec's [files](ui-spec.md#the-committed-files)** go to the default branch in one commit, `docs: UI spec for the approved plan`. `commit_files` writes it in a temporary worktree, never through a link, and only fast-forwards the branch. If a ticket merged meanwhile, the files are compared with the new state and tried again, at most 3 times. Without a change there is no commit, and the checkout may then have uncommitted changes.

If a commit fails, no ticket changes and the message says why. If a later step fails, the commits stay, the message ends with `The UI spec is already committed`, and approving again makes no second commit. `ui-spec.json` records the SHA-256 of each committed file under `committed`; that is how the next draft knows that you changed one on the default branch (`docs/ui/screens/demands.md was changed after SpoolHQ wrote it. Approving replaces it`). A plan with `No UI`, and a feature that changes no screen, commits nothing and leaves committed files as they are. The approve dialog says beforehand what is committed, and `spool plan approve` prints each commit.

With `git.remote` both commits are [pushed first](github.md#spoolhqs-own-commits). If the push of the images fails, they are untracked again and the message ends with `Nothing changed`.

**A feature's spec** replaces only the files that it changes, `spec.md` with its list of screens included; every other one stays byte for byte. It is right only for the spec it was made from. When that one changed on the default branch in the meantime, approving stops with `The UI spec changed since F02 was planned. Plan it again`.

Tickets [can't change the files](run-loop.md#the-approved-ui-spec).

### Approving a plan with a stack

**A plan made with a chosen template** applies it first (after the UI spec), in the app and in the CLI alike (`apply_stack`):

1. The plan and the [conditions](#choosing-the-stack) are checked again. If the project changed: `The repository or project.yaml changed since the plan was made. Generate the plan again` (`stack_changed` in the plan's problems).
2. The template is rendered into a temp folder, and every file is checked before one is written. A file that is already tracked stays as it is; only `.gitignore` gets the lines it lacks. An untracked file in the way, a `.gitignore` with uncommitted changes and a path through a link are refused by name.
3. The files are copied and committed as `chore: generate from <template> <version>`. The commit holds only these files: whatever else is staged, changed or untracked stays so. With `git.remote` SpoolHQ fetches first and [pushes the commit](github.md#spoolhqs-own-commits) before the next step.
4. `project.yaml` gets the commands, `template`, the coverage settings and the acceptance folder, as when a project is [created from the template](templates.md#what-spool-init---template-does), and the description becomes `TEMPLATE.md`. What you set yourself stays.
5. The drafts become `ready` and `stack.json` goes. Only then are the acceptance cases written.

**A plan made for a new stack** leaves the repository as it is. After the same checks, `project.yaml` gets the commands, and `<workspace>/.spoolhq/setup.json` the setup ticket's id, the languages and the dependencies: approving the plan approves those for that ticket. For [existing code](#existing-code-without-a-test-command) it is the same, with `existing: true`; when what code finds there or the missing commands changed since the plan, or an approved package is declared by now, approving stops (`stack_changed`). Then the drafts become `ready`. `setup.json` is the only source of the [setup ticket's rules](run-loop.md#the-setup-ticket), and no later ticket gets its id.

If a step fails, the repository, `project.yaml`, `TEMPLATE.md`, `setup.json` and the tickets are put back, and the error says what failed: `cannot apply fastapi-react; nothing changed: …`. The UI spec's commits stay, and so does a template that is already on GitHub: the error then says `couldn't put back main on GitHub`, and approving again goes on from there. The template's commands don't run here; the first ticket's gates run them.

### Approving a plan in the repository

With [`plan: repository`](project-yaml.md#a-plan-in-the-repository-two-files), approving makes one commit, `docs: approve T04 to T09` (`services/planner/approval_commit.py`). In this order:

1. Every check, those of the [changed plan](project-yaml.md#changing-the-plan) included, before anything is written.
2. New reference images and a chosen template, each as its own commit, as above.
3. The new tickets' entries in `ticket-state.json`: `ready`, with the draft's tracker reference.
4. One commit with the tickets (without `status` and `tracker_ref`), the drafted spec, the UI spec's files, the shared settings that the stack brings, `TEMPLATE.md` and `setup.json`.
5. The drafts, the drafted spec and `stack.json` leave the workspace.

If a step fails, everything goes back, except committed reference images and a template that is already on GitHub, as above. If SpoolHQ is stopped, the project still loads, and approving again finishes the job without a second commit of the same content:

| Stopped after | What is there | Approving again |
| --- | --- | --- |
| 1 | Nothing changed | Starts over |
| 2 | The images' or template's commit | Finds them there and goes on |
| 3 | Also state entries, which count for nothing while the tickets are drafts | Writes them again |
| 4 | The plan is approved; the drafts are leftovers and ignored | Removes the leftovers |
| 5 | Everything | `nothing to approve` |

## Each item says how it is checked

An item is only reviewable if reading the change and the repository shows it holds, or a gate that runs a command checks it. The planner says which for every item; code checks the answer.

- In a ticket file the check ends the item's line as an HTML comment, `<!-- check: diff -->` or `<!-- check: gate:test -->`, so a rendered ticket doesn't show it and the frontmatter round-trips through ruamel.yaml unchanged. The tickets store reads it into the item's `check` and leaves it out of the item's text, so review verdicts still match items by text.
- **Declared gates** come from `project.yaml`: `install`, `lint`, `test` when their command is set, `format` with `format_check` or `format`, `smoke` with a command and `gates.smoke.enabled`, `file_size` while `gates.max_file_lines` isn't 0, and always `acceptance`, `test_guard` and `secret_scan`. A `gate:<name>` outside them is refused, and the message lists the ones that exist.
- **The backstop**: an item whose text names `PROGRESS.md`, `DECISIONS.md`, `docs/decisions/`, the run note or the agent's report is refused whatever its check, compared case-insensitively (the notes names follow SpoolHQ's [home](integration.md#notes-files), so an item may name a repo's own `DECISIONS.md`). It is that fixed list, not a reading of the prose: "records the reviewer's decision" passes. It exists for dogfood run 2's T11, whose item "DECISIONS.md covers the required assumptions, …" no change could prove.
- **The reviewer** gets `gate:<name>` items through the same path as items naming a configured command ([review](review.md)): the gate proves only the assertions the case file's `gate_asserts` gives it, and the reviewer judges the rest, with the gate's result named (704). A gate that was skipped or had nothing to check counts as not passed.
- **Plans written before this** have no markers. Nothing rewrites them and nothing blocks them: an unmarked item is read as `diff`, the backstop doesn't apply to it, and the plan overview's `warnings` carry one `unvalidated_checks` entry naming the tickets, shown in the banner and as one `note:` line in `spool plan show` and `generate`. Re-planning the project brings its drafts onto the new format; edited and approved tickets stay as they are, so add markers by hand where you want them checked.
- The Tickets tab's drawer shows each item's check as an icon and a label (`Diff`, `Gate: test`, `Diff · not validated`, or `Invalid check: …`); a refused item is a problem in the banner with its reason, and Approve plan says "Fix N problems first".

Tickets drafted from a request (Add ticket) don't ask for checks yet; their items are unmarked and reported as unvalidated.

## Commands

| Command | What it does |
| --- | --- |
| `spool plan generate <project> [--template-description FILE]` | [Chooses the stack](#choosing-the-stack) of an empty project and prints it with its reason, a new stack with its dependencies. For [existing code](#existing-code-without-a-test-command) it prints the packages that the setup ticket adds. Runs the [design run](#the-design-run) when one is needed, then the planner (with the stored `TEMPLATE.md` when no file is given) and prints the number of drafts written with their hours, the kept and deleted tickets, the critical path, what the planner understood and any plan problems. Exits 1 with the error if the plan fails. |
| `spool plan show <project>` | The drafts with their estimates, dependencies and, with a UI, their screens, the total, [what the planner understood](#what-the-planner-understood), and the plan problems (or `none`). |
| `spool plan approve <project> [--yes]` | Names [files that aren't ready](#files-the-user-has-to-provide) and asks first. Commits the plan's [UI spec](#approving-a-plan-with-a-ui) and new reference images and prints both commits. Puts a chosen template into the repository, or approves a new stack's dependencies for its setup ticket, and prints what it set. Moves every draft to `ready` and writes the generated tickets' acceptance cases, or exits 1 naming every problem. |
| `spool feature add\|list\|show\|edit\|plan\|discard <project> …` | Writes, lists, shows and changes [feature briefs](#planning-one-feature), plans one and [discards](#discarding-a-feature) one. `edit <id>` takes `--title`, `--file <path>` (`-` is stdin) or both. `show` also says what stands in the way. |
| `spool bug add\|list\|show\|edit\|plan\|discard <project> …` | The same for [bugs](#planning-a-bug). `add` takes `--title`, `--happened`, `--expected` and `--steps`, or `--file` with [the three headings](ticket-format.md#bug-reports). `edit` changes only what you give, and `--steps ""` removes the steps. Each of the two commands refuses the other kind: `F01 is a feature. Use spool feature`. |

They run locally; the daemon is not needed. `generate` uses your logged-in `claude`, like `spool review`.

## API

Both need the token; errors use the [API's error format](api.md#errors).

| Route | What it does |
| --- | --- |
| `POST /api/projects/{name}/plan/generate` | Body `{"template_description": null}` (optional). Checks the project, [the planner's agent](agents.md#is-a-role-ready), `CONTEXT.md` and the ticket files at once (404 for an unknown project, 409 for the rest), then starts the planner on the daemon's worker and returns **202** with `{"run_id", "run"}`. One plan per project at a time (409). |
| `POST /api/projects/{name}/plan/approve` | 200 `{"approved": ["T01", …]}`, or 409 with the same message as the CLI: `plan_invalid` with the [problems](api.md#plan-summary) when the plan has any, else `conflict`. |
| `GET /api/projects/{name}/plan` | The [plan summary](api.md#plan-summary): state, size, problems and the plan's own run. |
| `POST /api/projects/{name}/plan/cancel` | Asks the planner to stop and returns its run; the run ends as `cancelled` as soon as the agent is gone. 409 `conflict` when no plan is being generated. |
| `GET /api/projects/{name}/plan/ui-spec` | The [UI spec in parts](api.md#the-plans-ui-spec), read from `UI.md`. |

The planner's work is recorded in the [run log](runs.md) as a run of kind `plan` (ticket id `plan`) with one attempt of kind `plan` in `runs/plan/<NNN>/` (its transcript) and the attempt's usage (input, output and cache-read tokens, so `spool runs show` gives the weighted total the budget counts). The run ends `done` (`18 draft tickets written`), `blocked` with the error, or `cancelled` when you cancel it or the daemon stops.

**Its steps** are `step` events like a ticket run's: `stack` (only when a stack is [chosen](#choosing-the-stack) or used again), `code_map`, `ui_spec`, `plan`, each `running`, then `passed`, `failed` or `skipped`. `attempt` counts how often the step's agent was asked (2 after an invalid answer), and a stack or UI spec that needed no new run is `skipped` with `reused` saying why. The step that a cancel cut off ends as `skipped`. The agent's own events (`agent.tool_call` and the rest) are recorded as they come, so the app shows what it is doing.

**Cancelling** stops only the planner. No ticket changes: the cancel is looked at again under the ticket lock, just before writing, and once the files are being written the plan finishes. A `UI.md` that was already written stays and is used again by the next plan. A code map that is being built, or a Graphify that is being downloaded, stops too.

## Drafting tickets

`draft_tickets()` (`services/planner/draft.py`) turns a short request into 1 to 3 draft tickets and writes no files. It runs the planner role's backend once with the planner's read-only policy, 30 turns and per-ticket budget, and the prompt `ticket-draft.md.j2` (next to `planner.md.j2`, overridable as `<workspace>/prompts/ticket-draft.md.j2`). Its variables, all already escaped:

| Variable | Contents |
| --- | --- |
| `request` | The request (untrusted) |
| `spec` | `None` when `CONTEXT.md` is blank or init's starter; else `text` (at most half of `context.max_chars`, cut at a line) and `note` |
| `tickets` | `id`, `title`, `status`, `phase` and `screens` of every existing ticket; the default prompt shows the screens only with a UI spec |
| `has_ui` | Whether the project has a readable UI spec. Without one, nothing in the prompt is about screens |
| `ui_screens` | `None`, or `text` (untrusted; one line per [screen a ticket may name](ui-spec.md#what-a-ticket-gets): id, route, status and, when it comes from the committed spec, its file; whole lines up to an eighth of `context.max_chars`) and `note` (how many were left out) |
| `phase` | The highest phase in use (0 without tickets), for the example |
| `test_item` | `` `just test` passes `` |
| `previous_error` | `None`, or why the last answer couldn't be read |
| `shell_reads` | As for the planner: `True` for a Codex backend (decision 693) |
| `code_map` | As for planning, capped at a quarter of `context.max_chars` |

The answer is a `<drafts>` block with `{"drafts": [...]}`. If its shape can't be read (no block, not JSON, not 1 to 3 objects with refs `D1`, `D2`, `D3` in order), it is retried once with the reason, then fails with "The planner's answer couldn't be read". Everything else is checked per draft and reported as problems (`schema`, `unknown_dependency`, `cycle`, `missing_done_when`, `estimate_too_high`, `unknown_screen`, and `unrunnable_command`, which doesn't block saving) with the field to fix; `estimate_h` is 0.5 to 8, and the prompt asks for one ticket unless the work is over 8 hours or has one of the [reasons to split](#the-rules-the-default-prompt); a missing test item is appended, as for a plan. With a UI spec a draft names its `screens` and `ui_shell`, as a planned ticket does, but `existing` screens stay and an unknown one doesn't ask the planner again. Without one both are cleared. The daemon runs it as a draft job (`services/runloop/drafting.py`, `DraftJobs`), recorded as a run of kind `draft` (ticket id `draft`, attempts in `runs/draft/<NNN>/`); see the [API](api.md#drafting-tickets).

## Describing an existing project

A project that was there before SpoolHQ has code but no spec. `describe_project()` (`services/planner/describe.py`, T141) reads the commit that is checked out and says what the product does today, so that agents have it as background. It runs the planner role's backend with the planner's read-only policy, turns and per-ticket budget, and the prompt `describe.md.j2` (overridable as `<workspace>/prompts/describe.md.j2`). Its variables, all already escaped:

| Variable | Contents |
| --- | --- |
| `folders` | `None`, or `text` (the top folders, one per line; untrusted) and `note` (how many were left out) |
| `docs` | `None`, or `text` (the documentation files, those near the root first; untrusted) and `note` |
| `code_map` | As for planning |
| `previous_error` | `None`, or why the last answer couldn't be used |
| `shell_reads` | As for the planner |

**The answer** is a `<description>` block with `summary`, `features` (1 to 40, each with `name`, `what` and `files`), `structure`, `data`, `outside` and `unconfirmed`. It is untrusted, and code checks all of it:

- A path has to be a file or folder in that commit. Links, submodules, `.spoolhq/`, absolute paths and `..` never are. Any other path is dropped from its entry.
- A feature needs a file or folder with code in it. `.md`, `.rst` and `.txt` files and everything under `docs/` are documentation. A feature with nothing else moves to `unconfirmed`.
- Each text becomes one line of plain text with a limit (a feature's is 500 characters in the text; the answer's own is kept up to 4,000), without closing tags, links and block markers. Known secrets are redacted.
- When the shape can't be read or no feature is left, there is one retry with the reason, then "The description couldn't be read".

**The text** is written by `description_text`: the summary, `## Features`, `## How it is built`, `## Data`, `## Other services` and `## Commands`, whose commands come from the project's settings. Empty parts are left out. It has at most 20,000 characters: first the features' texts get shorter, then "How it is built" goes, then the last features, and a note says what is missing. The prompt asks for less than 9,000 characters for all features together and less than 20,000 for the whole, so that this is rare. `describe.json` keeps the full text of each feature that was shortened or left out, and of "How it is built", redacted like the text, until the text is confirmed; the app and `spool context show` list them.

**The job** (`services/runloop/describing.py`, `DescribeJobs`) is recorded as a run of kind `describe`. It puts the text into the draft of `CONTEXT.md` on this machine, unless the user wrote there meanwhile. After a failure or cancel the text is as it was. `.spoolhq/describe.json` in the workspace marks it, with the commit and what couldn't be confirmed.

**Until the user confirms it, no agent gets it.** `context_status` (`services/projects/context_state.py`) answers `missing`, `unconfirmed` or `confirmed` for the daemon, the CLI and the app. Confirming commits `CONTEXT.md` with `docs: describe the project` when the plan is in the repository, and only marks it when the plan is on the machine. In an existing project whose plan is in the repository, a text that the user wrote is confirmed the same way; agents get that one before too, as they always did.

A draft is offered while there is no confirmed text, in a project without a template whose default branch has files besides SpoolHQ's own.

**No plan is generated from a description**, confirmed or not: it would plan what is already there. [Drafting tickets](#drafting-tickets) works, before and after.

**In the app** the Spec tab has all of it: the offer over an empty text, the steps with Cancel, and a bar for the unconfirmed text with what was shortened, left out or not found in the code. Confirm says first which branch the text is committed to and whether it is pushed. A job that the CLI started shows there too. The run history lists it as "CONTEXT.md from the code".

```sh
spool context draft my-app      # shows the steps and waits; Ctrl+C cancels
spool context show my-app       # the text, its state, what was shortened, and what the code doesn't show
spool context confirm my-app    # says where it is committed, and asks
```

## Real run

`tests/services/planner/test_real_run.py` (marker `real_agent`, skipped unless `SPOOLHQ_REAL_AGENT=1` and `claude` is logged in) plans a three-paragraph spec for a small CLI tool and checks the plan validates. On 2026-10-25 it took one call: 19,138 input tokens (15,506 of them cache reads) and 3,414 output, 8,596 weighted, for six tickets.

## Known limits

- **The mark of a description stays on the machine that made it.** On a teammate's machine the committed text is a confirmed spec like any other, so Generate plan isn't refused there.
- **A daemon killed in the middle of an approval puts nothing back.** If the template's commit is there but `project.yaml` has no commands, undo the commit or set the commands. With `git.remote`, a commit of images or a template that wasn't pushed yet needs one `git push`.
- **The spec isn't trimmed.** The whole `CONTEXT.md` goes into the prompt; a very large spec costs tokens on every turn.
- **Ids are not renumbered.** A plan with an id below the next free one is retried, not fixed.
