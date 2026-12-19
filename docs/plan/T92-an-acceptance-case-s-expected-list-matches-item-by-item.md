### T92 · An acceptance case's expected list matches item by item

An expected `json` list matches a list of the same length whose items each match in turn, objects by the fields they name, so a case like T11's says what its item says. *Depends on: T70 · 2 h*

- `subset_mismatch` (`services/gates/acceptance.py`) compares lists item by item when both are lists of the same length; a different length is reported as `expected N items, got M`.
- A list mismatch names the first index that differs and quotes that item, not the first 80 characters of the whole response.
- Scalar lists still compare by equality, since equal lists stay equal; only cases with objects inside lists change result.
- `docs/gates.md`'s matching sentence and a new decision say lists now match by subset, item by item, and why.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §6 and proposal A.

Done when:

- [ ] `[{status: Open} ×3]` matches three full demand rows that are each `Open`, and fails on two rows or on one `Resolved` row <!-- check: gate:test -->
- [ ] Every existing acceptance test passes unchanged, scalar lists still compare by equality, and `true` still never equals `1` <!-- check: gate:test -->
- [ ] A length mismatch reports both lengths, and an item mismatch reports its index and quotes that item <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->
