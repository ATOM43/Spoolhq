### T124 · A stack without a template

When no template fits, the plan names the stack, and its first ticket sets the project up. *Depends on: T123 · 3 h*

- Fixed `just` commands, the same for every stack.
- One setup ticket that every other ticket depends on.
- A repository that can't be installed yet doesn't block that ticket.
- Approving the plan approves the dependencies it shows.

Done when:

- [ ] An empty project without a fitting template can be planned, approved and run
- [ ] `just lint` and `just test` pass locally, and the work is pushed
