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

- [ ] A brief becomes draft tickets while another ticket runs
- [ ] Approved, finished and edited tickets stay untouched
- [ ] Every part of the brief has a check or a reason
- [ ] A small brief gives one ticket, shown by a real run
- [ ] Brief and tickets go into the repository with one commit, and a clone shows the feature and its state
- [ ] Implementer and reviewer get the brief
- [ ] Finished tickets cost the planner one line each
- [ ] `just lint` and `just test` pass locally, and the work is pushed
