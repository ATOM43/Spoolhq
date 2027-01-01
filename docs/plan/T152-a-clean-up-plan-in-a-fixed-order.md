### T152 · A clean-up plan in a fixed order

A bad repository becomes a good one without breaking. *Depends on: T142, T151, T173 · 4 h*

- Kinds of tickets in this order, which code checks: make it run (only when broken), pin today's behaviour with tests, security fixes, restructure, rules on.
- At most about 10 tickets per clean-up, the worst parts first. The next audit shows what is left.

Done when:

- [ ] A restructure ticket without a pin ticket before it is refused
- [ ] Each security fix is its own ticket with a test that fails before and passes after
- [ ] The plan names the findings it leaves for later
- [ ] `just lint` and `just test` pass locally, and the work is pushed
