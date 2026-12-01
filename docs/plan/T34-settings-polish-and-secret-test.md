### T34 · Settings polish and secret test

Bring Settings in line with the design and let each secret be tested. *Depends on: T33 · 1.5 h*

- Underlined tabs, ✕ and a footer with **Done**.
- The Agent SDK without a key is shown as optional, not a warning.
- Each secret as a password field with **Save**, **Test** and **Remove**.
- A daemon endpoint that tests a stored secret with one read-only call and returns only a fixed message.

Done when:

- [ ] Settings matches the design, with the spec winning where they differ
- [ ] Each secret can be tested without the value ever leaving the daemon
