### T153 · Gates for pin and restructure tickets

A clean-up can't change what the app does. *Depends on: T146, T152 · 4 h*

- A pin ticket changes only tests, and they pass on the untouched code.
- A restructure ticket can't change what a pinned test expects. Moving a test or correcting its imports is allowed. The code it changes is covered by a pinned test, or is named for the reviewer.

Done when:

- [ ] Each rule has a ticket that breaks it and is sent back, and one that keeps it and passes
- [ ] `just lint` and `just test` pass locally, and the work is pushed
