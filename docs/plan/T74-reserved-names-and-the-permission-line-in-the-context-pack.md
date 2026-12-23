### T74 · Reserved names, and the permission line where the agent reads it

Two small defects that each cost the run a deliverable or a ticket. *Depends on: T46 · 2 h*

- **Reserved-name collision.** At project creation, the spec is checked against
  the template's reserved filenames (`PROGRESS.md`, `DECISIONS.md`,
  `docs/progress-archive.md`, `docs/decisions/`). When the spec names one as a
  deliverable, SpoolHQ's own file moves aside — `docs/decisions/INDEX.md` — and
  the collision is recorded in the project's decisions. The spec's deliverable
  is never silently redefined. (Since T112 the collision can use SpoolHQ's own
  folder, `docs/spoolhq/`, instead of `docs/decisions/INDEX.md`.)
- **The permission line goes in the context pack.** The implementer treats the
  ticket prompt as the permission boundary and the repo's `CLAUDE.md` as
  advice: it read the grant in `CLAUDE.md` and declined to use it three
  attempts in a row (D13). So the prompt states, in the implementer's own
  context block, which commands it may run, naming the formatter and the
  frontend test runner explicitly, and that the project's command list is the
  common entry points rather than the limit. The template's `CLAUDE.md` keeps
  the same text as a second copy.
- Audit the context pack for any wording that reads as an enumerated
  permission list — the agent repeatedly referred to "the ticket's allowed
  command list" — and either make it accurate or remove it.

Done when:

- [ ] A spec naming `DECISIONS.md` as a deliverable generates a project whose
      SpoolHQ index is at `docs/decisions/INDEX.md`, with a decision recorded
- [ ] Replaying the dogfood run's T11 ticket produces a diff containing the
      spec's own `DECISIONS.md`
- [ ] A snapshot test of the rendered implementer prompt contains the formatter
      command and the "not the limit" sentence
- [ ] No string in the context pack enumerates permitted commands inaccurately
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
