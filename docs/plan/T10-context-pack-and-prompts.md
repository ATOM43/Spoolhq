### T10 · Context pack and prompts

What the implementer knows when it starts. *Depends on: T05, T09 · 2 h*

- The prompt combines the ticket, the relevant spec section, `PROGRESS.md`, `DECISIONS.md`, the repo's `CLAUDE.md`, and the last attempt's failures.
- Prompts are Jinja files in the repo, versioned and overridable per project.
- A size budget trims long inputs and notes what was cut.
- The agent ends by writing a short progress entry, which the orchestrator adds to `PROGRESS.md` at merge.

Done when:

- [ ] Snapshot tests of the rendered prompt for a fixture ticket
- [ ] A retry prompt contains the exact failing test names from the previous attempt
