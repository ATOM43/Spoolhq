### T151 · The audit of a repository

Know what is wrong before changing anything. *Depends on: T141, T164 · 4 h*

- Read-only. The user may write what bothers them. Code measures file sizes, lint, tests, coverage, import cycles and secrets. An agent reads the rest: layers, duplicated logic, dead code, security faults, missing error handling.
- One report, worst first, each finding with file and line. It proposes a structure to aim for in the repository's own language and framework, and keeps a structure that works.
- A secret in git's history is named, and the user is told to replace it. History is never rewritten.

Done when:

- [ ] Nothing in the repository changes
- [ ] Measured findings are the same in two runs
- [ ] The user can leave findings out and confirms the target
- [ ] `just lint` and `just test` pass locally, and the work is pushed
