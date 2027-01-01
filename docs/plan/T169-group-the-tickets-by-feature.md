### T169 · Group the tickets by feature

The Tickets tab groups by status only. In a project with several features one can't see what belongs together and how far each one is. Left out of T143 because of its size. *Depends on: T143 · 1.5 h*

- **Group by: Status or Feature** in the toolbar of the Tickets tab, remembered per project on this computer. Without a feature there is no choice.
- A group shows the feature's id, title, state and "2 of 5 done". Its id opens the brief. The newest feature is first, done ones are closed, and the tickets without a feature come last.
- Search, the phase filter and "Show done" work in both. A feature whose brief can't be read or is gone is still a group, with its id.

Done when:

- [ ] The list can be grouped by feature, and the choice is there again after a restart
- [ ] A project without a feature looks as before
- [ ] Every ticket is in exactly one group
- [ ] A very long title doesn't break the layout at 900 px
- [ ] `just lint` and `just test` pass locally, and the work is pushed
