### T173 · The audit: what an agent reads

Find what code can't measure, without reading every file. *Depends on: T151 · 3.5 h*

- An agent gets the measured findings and the code map, and reads only the worst areas that they point to, never every file.
- It adds findings about layers, duplicated logic, dead code, security faults and missing error handling. Each has a file and a line, which code checks.
- It proposes the structure to aim for, in the repository's own language and framework, and keeps one that works.
- The user may write what bothers them, leaves findings out and confirms the target. An unattended run takes all.

Done when:

- [ ] Nothing in the repository changes
- [ ] Every finding of the agent names a place that exists
- [ ] The user can leave findings out and confirms the target
- [ ] One measurement with and without the code map
- [ ] `just lint` and `just test` pass locally, and the work is pushed
