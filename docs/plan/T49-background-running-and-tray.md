### T49 · Background running and tray

Runs keep going when the window closes. *Depends on: T23 · 1.5 h*

- Closing the window leaves the daemon and any run going.
- A tray icon with Open and Quit.
- Quit stops the daemon and any running agent cleanly, with the run marked as cancelled, not interrupted.

Done when:

- [ ] Closing the window leaves a run going, and reopening shows it live
- [ ] Quitting from the tray stops the daemon and any running agent cleanly, with no leftover process
