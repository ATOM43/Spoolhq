# Open project, Add feature, Report bug, and the plan in the repository

Designed on 2026-12-30. Built by T136 to T147 and T162 to T172. The button for a feature became **New work** (T143), and a bug is its second kind (T145). Until a ticket is done, its part here is a plan and not a description of what SpoolHQ does.

## Why

Most people start with a project that already exists. SpoolHQ was made for new ones: Home has only "New project", planning means the whole product, and the plan lives outside the repository, so a teammate who clones it sees no tickets.

## The flow

1. **Open project** is the one entry on Home. The user picks a folder.
   - An empty folder, or "New project" in the same dialog: a new project.
   - A folder with code and no `.spoolhq/`: an existing project, step 2.
   - A folder with `.spoolhq/`: a SpoolHQ project, perhaps a teammate's. It opens with its plan. Its commands are shown and confirmed once before anything runs.
2. **Existing project:** it opens with what is there: without commands, with uncommitted changes, or with a failing test (T170). Each later step asks only for what it needs. SpoolHQ finds the commands, makes the code map with its own copy of Graphify, which it fetches on first use, and drafts `CONTEXT.md`: what the product does today. The user reads, corrects and confirms it.
3. **Generate plan** is only for a new or empty project. After the first plan, and in an existing project from the start, the buttons are **Add feature** and **Report bug**.
4. **Add feature:** the user writes a short brief: what it should do and for whom, with screenshots if there are any. The design run and the planner work from the brief, with `CONTEXT.md` as background. The new tickets are drafts above the list and are approved as today. Older tickets keep running, and new ones may depend on them.
5. **Report bug** (built by T145 as the kind Bug of New work): what happened, what should have happened, how to get there. A bug is one ticket, unless the report holds two with different causes. With T146 the ticket proves the bug first: a test that fails on main and passes on the branch.
6. **When a feature's last ticket merges,** its gist goes into `CONTEXT.md`. A bug doesn't change `CONTEXT.md`, unless the text itself was wrong.

## Two kinds of text

- `CONTEXT.md` describes the product as it is. It never says "add X".
- A feature brief is one short file per feature. The planner plans from it, its tickets link to it, and it stays as the record of why something exists. A bug report is the same kind of file. The Tickets tab can group the tickets by feature or bug, to show how far each one is (T169, T145).

## Where things live

In the repository, committed:

```text
.spoolhq/
  project.yaml          # shared settings: commands, gates, merge rules, limits
  CONTEXT.md
  TEMPLATE.md           # what the applied template says about itself, for the planner
  setup.json            # which ticket sets a new stack up, and its approved packages
  features/F01-<slug>.md
  bugs/B01-<slug>.md
  tickets/T01-<slug>.md
```

Only on the machine, in SpoolHQ's workspace: the repository's path, the choice of agents and models, `base_url` and endpoints, budgets, unattended mode and what it allows, the sandbox's extra paths and network, own prompts, drafts, run history, transcripts, and the state of a run.

In the workspace, `.spoolhq/` holds run data, not a plan. A plan kept on the machine lies directly in the workspace folder, as today. Logins stay where they are today.

`docs/ui/`, `tests/acceptance/` and SpoolHQ's notes stay where they are.

- **Approved means committed.** Drafts stay local. Approval commits the plan in one commit; new reference images and a chosen template keep their own, before it. Editing an approved ticket makes one commit.
- **"Done" comes from the ticket's git tag or its progress note** in the default branch's history. A ticket file in the repository has no status, so there are no status commits.
- **Agents can't change `.spoolhq/`.**
- **One runner per project.** Several people running tickets at once needs claims, which come later.
- **A plan that couldn't get into the repository** when the project was opened stays on this machine, and the project says so under its header until the plan is moved or the line is dismissed (T172).
- **"Keep the plan only on this machine"** is possible when a project is opened, for a repository that isn't the user's own, or a public one whose tickets shouldn't be readable by everyone. It has the same files, directly in the workspace folder.
- Existing projects keep working and move only when the user asks for it.

## Security

- A cloned `.spoolhq/project.yaml` holds commands from someone else. Nothing runs until the user has confirmed them. When a pull changes them, they are confirmed again; an unattended run pauses.
- Settings that loosen safety or send data somewhere are never read from the repository. A repository file that has one is refused, with the setting's name.
- `CONTEXT.md`, briefs, bug reports and tickets are untrusted text in every prompt.
- No link inside `.spoolhq/` is followed.
- Drafting `CONTEXT.md` is a read-only run. The project's code runs only after the commands are confirmed, and in the sandbox.

## Later

A reviewer's follow-up becomes a bug with one click. GitHub Issues, first one way, then as a source; a person confirms each issue before it becomes a ticket. Claims, so that several people can run tickets.
