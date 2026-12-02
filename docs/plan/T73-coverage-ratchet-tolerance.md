### T73 · Coverage ratchet tolerance

Nine of the run's 32 rejections were fractions of a coverage point, and they produced tests aimed at the number. *Depends on: T48 · 1.5 h*

- `gates.coverage_tolerance_points` in `project.yaml`, default 1.0: a drop
  within the tolerance passes. `gates.coverage_mode` chooses `project` (today's
  whole-project figure, the default) or `changed_lines`.
- The failure message states the base figure, the new figure, the drop and the
  tolerance, so the arithmetic is not something the agent has to infer.
- Document in `docs/decisions/testing.md` why the ratchet is loose: a strict
  ratchet at a 99% baseline buys coverage-shaped tests, not tests.

Done when:

- [ ] A 0.6-point drop at a 99.1% baseline passes; a 3-point drop fails
- [ ] Replaying the dogfood run's T04 attempts, none is rejected for coverage
- [ ] `changed_lines` mode fails a ticket that adds an untested module while
      whole-project coverage rises
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
