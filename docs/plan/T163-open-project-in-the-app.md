### T163 · Open project in the app

One button, "Open project", for new, existing and shared projects: the folder decides what happens next. *Depends on: T140 · 2.5 h*

- **The origin of a repository with a plan.** `FoundPlanView` gets `origin` and `origin_push_blocked`, with the meaning and the code that `RepoInspectionView` has. A login in the address is never sent. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- **The button.** "Open project" replaces "New project" on Home, in the top bar and in the empty state. All of them open the same dialog.
- **The first step** is a folder field with "Browse…", and below it "Start a new project". A picked folder is looked at at once, a typed one on Enter or "Continue"; meanwhile it says "Looking at the folder…". An answer for a folder that is no longer in the field is dropped. An error shows under the field, in the daemon's words. What follows:
  - `new`: the form for a new project (Template or Empty repo) with the folder and name filled in.
  - `code`: the form for an existing repository with the name filled in.
  - `plan`: the short form below.
  - `project`: with one, that project opens. With several, "SpoolHQ already has projects on this folder" and a link for each.
  - `no_git`: "This folder has no commit yet. SpoolHQ needs one to start from.", with `git init`, `git add .` and `git commit -m "Initial commit"`, one button that copies all three, and "Check again". SpoolHQ runs none of them.
  - `inside`: "This folder is part of the repository <root>", and a button "Open <root>" that looks at that folder.
- **"Start a new project"** leads to the form for a new project with nothing filled in. A folder there that isn't new or empty shows its error at the field, as before.
- **The two forms that create a project.** "Back" returns to the first step and keeps the folder. The tab "Existing repo" goes away. A name that the user typed is never replaced. "Where the plan is" has two choices: "In the repository (recommended)", the default, with who can read it and, for an existing repository, the commit on its branch and whether it is pushed; and "Only on this machine". A new project says at the remote: "An empty repository on GitHub. SpoolHQ pushes the first commit to it."
- **The short form for a plan** has the line "31 tickets, 30 done, on main", then name, remote and ClickUp list. The origin is offered with one click and never filled in by itself. It says that the commands come from the repository and that nothing runs before they are confirmed. A plan with a `problem` shows it in full as plain text; the button is disabled with "This plan can't be opened yet", and "Check again" looks once more.
- **While it works, and after.** The two new steps show like the others. When `can_cancel` is false, Cancel and Close are disabled with "It can't be undone any more. This finishes in a moment." When the plan's step was skipped, the dialog stays and says why, and that the plan can be moved later in Settings. Otherwise it closes: a created project opens on its spec, one with a plan on its tickets with the toast "Project opened". "Fix" after a failure works for every form.
- In the daemon only the first point changes.

Done when:

- [ ] An empty folder, a folder with code, one with a plan, one that is already a project, one without git and a subfolder each lead to the right next step
- [ ] A teammate's repository opens in the app with its remote on offer, and nothing of it runs before the confirmation
- [ ] A new project has its plan in the repository, unless the user chose the machine or it can't be committed; then the app says why
- [ ] The dialog works with the keyboard alone, and "Back" keeps the folder
- [ ] There are screenshots of each way in light and dark, from the real app
- [ ] `just lint` and `just test` pass locally, and the work is pushed
