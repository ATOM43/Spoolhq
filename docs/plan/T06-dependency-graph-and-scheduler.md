### T06 · Dependency graph and scheduler

Decides what runs next and refuses broken plans. *Depends on: T05 · 2 h*

- Validate the graph: unknown dependency, cycle, duplicate id, each named in the error.
- `next_ready()`: the lowest-numbered ticket whose dependencies are all done.
- Allowed status transitions as a table; any other transition raises.
- Critical path and remaining hours for the UI.

Done when:

- [ ] Tests: a cycle is reported with its members; blocked cannot jump to done
- [ ] On the dashboard plan, `next_ready()` returns T01, then T02 once T01 is done
