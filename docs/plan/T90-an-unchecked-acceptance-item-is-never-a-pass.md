### T90 · An unchecked acceptance item is never a pass

An item the acceptance authoring pass declined goes to the reviewer even when it is marked `gate:acceptance`, so no item counts as met without a case or a judge. *Depends on: — · 1.5 h*

- `gate_checked` (`services/gates/runner.py`) leaves out an item whose number is among the case file's declined items; today it takes the acceptance gate's overall result, which is `passed` however many items were declined.
- The run loop and `spool review` pass the declined item numbers in.
- An item marked `gate:acceptance` that no case covers is reported once, as a plan problem in the drawer.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), "A hole to close first" and proposal B.

Done when:

- [ ] An item marked `gate:acceptance`, declined, with the remaining cases passing, reaches the reviewer and is not marked met by the gate <!-- check: gate:test -->
- [ ] An item marked `gate:acceptance` and covered by a passing case keeps the gate's answer <!-- check: gate:test -->
- [ ] An item marked `gate:acceptance` that no case covers is reported once as a plan problem <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->
