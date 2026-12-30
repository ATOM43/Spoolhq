### T154 · Rules are switched on last

A cleaned repository doesn't drift back. *Depends on: T153 · 3 h*

- The last tickets switch on lint rules, layers and limits. Until then, files over the limit may shrink but not grow.

Done when:

- [ ] A longer old file is sent back and a shorter one passes
- [ ] After the last ticket the limits hold for all files
- [ ] `just lint` and `just test` pass locally, and the work is pushed
