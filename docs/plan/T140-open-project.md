### T140 · Open project

One entry for new, existing and shared projects. *Depends on: T138, T139, T157, T159, T160 · 4 h*

- Picking a folder decides which of the three it is. The choice "Keep the plan only on this machine" is there, with a note for public repositories. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- A repository that has a plan opens with it. Until then only `spool init` can do that.
- The first commit of a newly created project is pushed when a remote is set. Today its tickets block until the user pushes once.
- When Graphify is missing: why it helps, one click to install the tested version, and Skip.

Done when:

- [ ] An empty folder, a folder with code and a folder with `.spoolhq/` each lead to the right next step
- [ ] Opening a folder that is already a project goes to it
- [ ] A failed Graphify install doesn't stop anything
- [ ] `just lint` and `just test` pass locally, and the work is pushed
