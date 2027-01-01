### T169 · Group the tickets by feature

The Tickets tab groups by status only. In a project with several features one can't see what belongs together and how far each one is. Left out of T143 because of its size. *Depends on: T143 · 1.5 h*

- **Group by**, in the toolbar: Status, the default, or Feature. It is remembered per project on this computer; a value that isn't known counts as Status, and storage that fails changes nothing on screen. Without a feature that has tickets there is no choice, and the list is by status.
- **A group by feature** shows the id, which opens the brief, the title, its state as icon and label, and "2 of 5 done". The newest feature comes first, by number. Tickets without a feature come last, as "Without a feature".
- **Inside a group:** drafts, waiting for approval, blocked, running, ready, done, and by id within each. Each row shows its status, as today.
- **A feature that is done is closed at first.** Each group can be opened and closed. That isn't remembered.
- **"Show done"** hides the done tickets in both groupings. A group of which everything is hidden stays as a closed line, so that its progress can be seen.
- **"2 of 5 done" always counts all tickets of the feature**, also with a search or a filter. A group without a match isn't shown then.
- A feature whose brief can't be read or is gone is a group with its id and "The brief can't be read" or "The brief is gone".
- A ticket of a feature shows the feature's id in the grouping by status, where there is one today; it isn't shown twice in the grouping by feature.
- While the features load or can't be loaded, the list is there by status, with the reason at the choice.

Done when:

- [x] The list can be grouped by feature, and the choice is there again after a restart
- [x] A project without a feature looks as before
- [x] Every ticket is in exactly one group
- [x] A very long title doesn't break the layout at 900 px
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Only the app changed. `TicketList.tsx` was at the line limit and is now split by what its parts do: `Board` (banner, toolbar, list), `Toolbar`, `StatusGroup` and `FeatureGroup`. `featureGroups` in `model/groups.ts` makes the groups from the tickets and looks up title and state in the features, and `model/group-by.ts` remembers the choice in the webview's `localStorage`, the first thing the app keeps there.

- **Looked at** in a browser with a scratch daemon, three features, at 1280 and 900 pixels, light and dark. That found two things, both fixed: a ticket title of 80 characters without a space made the table wider than the window, and the id of a brief that is gone opened a dialog with only an error.
- **The two parts that T171 hadn't looked at** are fine: the banner with a setup ticket, and the Commands section while that ticket waits. Only `just lock` there says "Change it in project.yaml" and not that T01 sets it up.
- The browser had a stand-in for the Tauri bridge, so the real window wasn't looked at.

Decisions 1026–1030.
