### T48 · Quality gates for projects

Stop weakened tests, leaked secrets and unreviewed dependencies from reaching main. *Depends on: T46 · 2 h*

- A built-in **test guard** gate: fails when the ticket's diff deletes test files or test functions, adds skip markers (`pytest.mark.skip`, `xfail`, `.skip(`, `.only(`), or lowers coverage below the base branch's, unless the ticket's "Done when" explicitly names the removal.
- A built-in **secret scan** of the diff: common key and token patterns and high-entropy strings in added lines; a hit fails the gate and never prints the secret itself.
- **New dependencies** in a lockfile or manifest send the ticket to approval through the merge policy, with the rule "Adds dependencies: <names>".
- The fastapi-react template's `just lint` gains what SpoolHQ uses on itself, where missing: mypy strict, ruff `S`, the UTF-8 rule, layer rules, and a coverage floor.

Done when:

- [ ] A ticket that deletes or skips a test fails the test guard
- [ ] A ticket that adds an API key fails the secret scan without printing it
- [ ] A ticket that adds a dependency waits for approval
