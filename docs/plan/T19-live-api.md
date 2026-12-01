### T19 · Live API

What the app reads, and a live stream of what the agent is doing. *Depends on: T07, T13 · 2.5 h*

- REST endpoints for projects, tickets, runs and settings; a WebSocket stream of run events.
- A TypeScript client generated from the OpenAPI schema.
- Paged run history; ETags so a ticket edited in a file and in the app at once is never overwritten silently.

Done when:

- [ ] API tests for every endpoint, including a conflicting edit
- [ ] A test client receives every event of a fake run, in order
