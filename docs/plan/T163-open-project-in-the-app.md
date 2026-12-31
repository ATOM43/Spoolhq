### T163 · Open project in the app

One button for new, existing and shared projects: the user picks a folder, and the app leads on. *Depends on: T140 · 2.5 h*

- "Open project" replaces "New project" on Home, in the top bar and in the empty state. The dialog starts with a folder field with "Browse…", and "Start a new project" below it. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- A chosen folder is looked at at once with `POST /api/repos/inspect`. `new` leads to the form for a new project (Template or Empty repo), `code` to the form for an existing repository, `plan` to a short form with name, remote, ClickUp list and "31 tickets, 30 done, on main", and `project` to that project, or to links when there are several. `no_git` shows `git init`, `git add .` and `git commit -m "Initial commit"` to copy, with "Check again"; SpoolHQ runs none of them. `inside` offers the repository's folder. An error shows under the field.
- "Back" returns to the first step and keeps the folder. The tab "Existing repo" goes away. The name is filled in from the answer.
- Both creating forms ask "Where the plan is": "In the repository (recommended)", with who can read it and, for an existing repository, the commit and the push it makes; or "Only on this machine". Until this ticket the app always sends `machine`.
- When the plan's step was skipped, the dialog says why before it opens the project. While a job can't be cancelled any more, the button says so.
- A new or existing project opens on its spec, one with a plan on its tickets.

Done when:

- [ ] An empty folder, a folder with code, one with a plan, one that is already a project and one without git each lead to the right next step
- [ ] A teammate's repository opens in the app, and nothing of it runs before the confirmation
- [ ] A new project has its plan in the repository, unless the user chose the machine or it can't be committed; then the app says why
- [ ] The dialog works with the keyboard alone, and "Back" keeps the folder
- [ ] Screenshots of each way in light and dark, from the real app with a scratch home
- [ ] `just lint` and `just test` pass locally, and the work is pushed
