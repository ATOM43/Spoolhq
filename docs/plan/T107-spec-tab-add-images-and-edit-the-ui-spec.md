### T107 · Spec tab: add images and edit the UI spec

The user adds screenshots and corrects the UI spec in the app, not in the repository's folders and another editor. *Depends on: T103, T105 · 4 h*

- `GET`, `PUT`, `PATCH` and `DELETE` for the reference images; adding or removing one is a commit on the default branch, never a loose file in the checkout.
- An optional note and view (`current` or `target`) per image, kept in the workspace and given to the design run.
- `GET` and `PUT` for the text of `UI.md`, with ETag; read-only while planning runs and once the plan is approved.
- The Spec tab gets a switch, Task and UI, with the images and the UI spec's text and errors.

Done when:

- [x] The user can add, describe and remove reference images in the app
- [x] Adding an image never leaves the checkout with uncommitted changes
- [x] The design run gets what the user says about each image
- [x] The UI spec can be read and edited in the app until the plan is approved, with its errors shown
- [x] Every disabled or read-only part says why
- [x] Projects without images behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Daemon: `services/planner/ui_images.py` (list, add, remove, describe), `services/runloop/ui_text.py` (the text and when it is read-only), `api/routers/ui_references.py`, the text routes in `api/routers/plan.py`, and a body limit of 7 MiB for the image `PUT` only.
- App: `widgets/spec-editor` has the switch (`SpecTab`), the shared text editor (`TextEditor`, taken out of `SpecEditor`), `UiSpecPart` and `ReferenceImages`. The planning panel and the draft banner have **Open UI spec** next to each line that names `UI.md`.
- The app's bridge (Rust) refuses `PATCH` and percent-encoded paths, and no Rust file was to change. So each image route also takes `?file_name=`, and `POST` does what `PATCH` does.
- Settled where the ticket was silent: an image is only added or removed while the default branch is checked out, because the design run reads the checkout; a name that differs only in case is refused; an image that would stop the design run is listed with the reason.
- Known limits: an uncommitted image copied in by hand makes the checkout dirty, so no other image can be added until it is committed or removed. No previews: the CSP stays as it is. Dropping files works in a browser but most likely not in the desktop app: Tauri's own drop handler takes them until `"dragDropEnabled": false` is set for the window in `tauri.conf.json`, which this ticket was not to change. **Add images** works in both.
- Decisions 812 to 816.
