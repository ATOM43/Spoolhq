### T106 · Agents get the screens of their ticket

The implementer builds from the approved UI spec and the reviewer checks against it. *Depends on: T104, T105 · 3 h*

- One function collects a ticket's part of the committed spec from the default branch: the shared sections, its screens and the other open tickets with the same screens.
- The implementer gets it right after the ticket, with rules, before any other context gets room; only whole screens are left out.
- The reviewer gets the same block; a clash is a `contradicts` problem, and a small one stays `edge`.
- The reviewer also gets the repo's own `DECISIONS.md` when SpoolHQ's notes have their own folder.
- The planner no longer copies the spec into tickets.
- A finished screen always keeps its committed description.

Done when:

- [x] A UI ticket's implementer and reviewer get the shared rules and exactly that ticket's screens
- [x] Both read the approved version from the default branch
- [x] A clash with the spec that a user would notice sends the ticket back; a small one becomes a follow-up
- [x] A finished screen always keeps its description
- [x] The reviewer gets the repo's own decisions
- [x] Projects and tickets without a UI behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Daemon: `ticket_ui` in `services/runloop/screens.py`, used by the run loop, `spool prompt show` and `spool review`; `UiView` and `ui_block` in `services/context`; `ReviewInputs.ui`; `committed_ui` is now public in `services/planner/ui_commit.py`; `split_spec` keeps a finished screen's description.
- Settled where the ticket was silent: one broken screen file costs only the tickets that name it; when the shared sections don't fit, the ticket stops with the usual message about `context.max_chars`; the reviewer always gets every screen of the ticket, since its prompt has no budget; a spec file newer than the change's base still counts as `against`; the retry prompt says "the UI spec" instead of "a recorded decision" for such a problem.
- The rendered prompts without a UI were compared with those of the templates from before: identical.
- Known limits: the app still labels every `contradicts` problem "Goes against a decision". The phase line about a missing part comes with every attempt.
- Decisions 807 to 811.
