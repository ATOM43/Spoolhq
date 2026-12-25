### T108 · Add ticket names its screens

A ticket added after planning can name its part of the UI spec, so its agents see it too. *Depends on: T104, T106 · 2.5 h*

- One reader for the screens a ticket may name: `UI.md` while a draft plan made with it waits, else the committed spec on the default branch.
- `screens` and `ui_shell` when a ticket is added or edited, checked against that; an unknown screen is refused and nothing is written.
- The planner names both in the tickets it drafts from a request; an unknown screen is a problem on the draft.
- `GET /api/projects/{name}/ui-screens`, and `--screen` and `--ui-shell` for `spool tickets new`.
- A Screens field in the new ticket form, each planner draft and the edit form.

Done when:

- [x] A ticket added by hand, by the planner or by the CLI can name its screens and the app shell
- [x] An unknown screen is refused, or shown as a problem on that field, and nothing is written
- [x] An existing ticket's screens can be changed in the app
- [x] The implementer and the reviewer of such a ticket get its part of the UI spec
- [x] Projects without a UI spec behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Daemon: `services/planner/ui_screens.py` (`ui_screens`, `screens_for`, and `committed_spec`, moved there from `services/runloop/screens.py`), `UiScreens` and `screen_problems` in `services/scheduler/create.py`, both fields in the drafts and their prompt, `api/routers/ui_screens.py`, two options of `spool tickets new`. `spool tickets draft` prints a draft's screens and `--save` keeps them.
- App: `features/ticket-edit/ui/ScreensField.tsx`; the checkbox list of "Depends on" is now `CheckList`, which both use.
- The draft prompt without a UI spec was compared with the one from before, for 16 combinations of its inputs: identical.
- Settled where the ticket was silent: `create_ticket` takes the reader's whole result, not only the ids, so that a refusal can say that the spec is turned off or can't be read, and so that the shell can be named in a spec without screens. Ids stand in single quotes, as `quote` writes them. A spec that can't be read counts as none for a draft.
- Known limits: as with `depends_on`, a changed list is checked as a whole, so a ticket with an old unknown screen needs that one unticked before another can be added.
- Decisions 817 to 819.
