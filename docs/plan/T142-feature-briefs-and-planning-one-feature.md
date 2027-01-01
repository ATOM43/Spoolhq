### T142 · Feature briefs, and planning one feature

A brief for one feature, and a plan for only that, in the daemon and the CLI. *Depends on: T137 · 4 h*

Planning means the whole product today: it reads `CONTEXT.md`, replaces every draft that nobody edited, and puts every kept ticket into the prompt with its full text. The app follows with T143. ([design](../design/open-project-and-the-plan-in-the-repository.md))

- **The brief.** `features/F01-<slug>.md` in the plan's folder, with the frontmatter `id`, `title`, `created` (a date) and markdown below. The title is one line of at most 80 characters, the text isn't blank and has at most 20,000. Ids are `F` and at least two digits, one above the highest in the briefs on the machine, in the repository and in the tickets' `feature`.
- It is a draft on the machine until its plan is approved. Then it goes into the repository with the same commit, or stays where it is when the plan is on the machine. A draft can be edited and discarded. An approved one can't be changed: "F01 is approved. Describe the change as a new feature".
- `committed.py` reads `features/*.md` by the rules for tickets: no links, at most 1 MB, UTF-8. A damaged one only fails itself. The move of a plan takes them both ways. The state comes from the tickets: `draft` (no ticket, or only drafts), `open`, `done`.
- **Tickets name their feature.** `TicketMeta` gets `feature`, an id or nothing. Only code writes it; what a model says about it is ignored. Editing a ticket in the app keeps it.
- **Planning a feature.** `generate_plan` and the job take a feature's id. The brief is the task: its parts, evidence, data files and "What you understood" come from it alone. `CONTEXT.md` comes in its own block `<product>`, as background; nothing is planned because it stands there. The prompt says: plan only the brief, a small one is one ticket, split only for the three reasons that are there already, use what the code has. The rules for a whole product are left out.
- Kept tickets that are `done` are one line each: id, title, feature. Open ones come in full. This holds for a whole plan too. New tickets may depend on any ticket, done or open. Their phase is the highest phase of the kept tickets plus one, and the model's own stages count from there.
- The design run comes first as today, with the brief as its task and `CONTEXT.md` beside it, when the project has a UI spec turned on.
- **What it replaces:** only drafts of the same feature that nobody edited. Everything else stays byte for byte.
- **One plan waits at a time.** Planning a feature is refused while `plan.json` has drafts of another feature or of a whole plan: "Approve or discard the drafts of F01 first". Drafts written by hand don't count. Generate plan is refused the same way while a feature's drafts wait.
- **It is also refused,** before an agent starts, when `CONTEXT.md` is `missing` ("Describe the project first: one sentence in CONTEXT.md is enough") or `unconfirmed` ("Confirm CONTEXT.md first"), when the project has no commands or no ticket and no code yet ("Generate the first plan from CONTEXT.md"), and while planning, drafting or describing is going on or the plan is being moved. A run may go on beside it. A project described from its code (T141) may plan features.
- **Approving** works as today and takes the brief along, with the subject `docs: approve T33, T34 for F01`. A brief that changed since the planning stops it: "F01 changed since its plan was made. Plan it again".
- **Discarding** removes the brief's draft and all its drafts, edited ones too, after a question that says how many were edited. It never touches an approved ticket. A feature with one can't be discarded.
- **Who gets the brief.** Implementer, reviewer, resolver and the writer of acceptance cases, for a ticket with a `feature`, in a block `<feature>` beside `CONTEXT.md`, within the limits for context that exist. It is data, never an instruction. The reviewer still judges by the ticket's "Done when".
- **CLI and API.** `spool feature add <project> --title <text> [--file <path>|-]`, `list`, `show <id>`, `edit <id> --file`, `plan <id>`, `discard <id> [--yes]`. `plan` shows the same steps and result as `spool plan generate`. Routes for the same under `/api/projects/{name}/features`, with an ETag for editing. The plan's overview names its feature.
- Over about 1,200 changed lines without tests, docs and generated files, discarding and the routes become a ticket of their own, right after T165, and T143 depends on it.

Done when:

- [x] A brief becomes draft tickets while another ticket runs
- [x] Approved, finished and edited tickets stay untouched
- [x] Every part of the brief has a check or a reason
- [x] A small brief gives one ticket, shown by a real run
- [x] Brief and tickets go into the repository with one commit, and a clone shows the feature and its state
- [x] Implementer and reviewer get the brief
- [x] Finished tickets cost the planner one line each
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- **Briefs** are `services/tickets/briefs.py`: the file's format, which of two files with one id counts, the next id and the state. `services/projects/committed.py` and `plan.py` read `features/`, and a move of the plan takes the approved ones along.
- **A feature** is `services/planner/features.py`: add, edit and list, when it can't be planned, and whether its brief changed since. `generate_plan(…, feature=)` and `PlanJobs.start(…, feature=)` plan it; `spool feature` is `cli/feature.py`.
- **Agents**: `<feature>` in the prompts of the implementer, reviewer, resolver and the writer of acceptance cases, only for a ticket with a feature.
- `render.py` and `planning.py` were near 500 lines; the context's slots moved to `services/context/slots.py` and the plan run's record to `services/runloop/plan_record.py`.
- **Left out because of the size**: discarding and the routes, now [T166](T166-discard-a-feature-and-the-features-routes.md). What is here has 1,226 added and 245 deleted lines without tests, docs and generated files; about 150 of each were only moved.

**The planner's prompt** for a whole plan with 30 finished tickets of this repository's usual length: 58,127 characters before, 18,137 now. Without any ticket it is 16,530, as before.

**Real runs** on 2027-01-01 with Claude Code, `claude-opus-5-6`, in a clone of this repository at `c5e7076` with a short `CONTEXT.md`. Nothing was approved and nothing in the clone changed.

| Brief | Time | Tokens (weighted) | Result |
| --- | --- | --- | --- |
| Sort the projects on Home, remembered on this computer | 34 s | 55,131 | 1 ticket, 2 h, 9 items |
| Archive a project, and bring it back | 86 s | 214,843 | 1 ticket, 8 h, 16 items |

Both needed one answer, had no warning and planned nothing from `CONTEXT.md`. The reserve wasn't needed. What could be better:

- The second ticket is at both limits (8 hours, 16 items) and touches the daemon, the API and the app. Its estimate of 480 lines looks low.
- It gives archiving no command, although the CLI starts runs. The list of assumptions says so, where the user can correct it.
- A brief of one paragraph is one part, so "every part has a check" says little about its single sentences. A brief with a list is checked point by point.

Decisions 968–976.
