### T65 · A disconnected websocket must not raise on close

Navigating into and out of a project must not put a traceback in `daemon.log`: a client that has gone is a disconnect, not an auth failure, and no close in the events router may raise. *Depends on: — · 1.5 h*

- Establish why the events handler took the unauthorized branch during ordinary navigation, from the code and a reproduction, before changing anything.
- Every close in `api/routers/events.py` catches a vanished client, logs it at debug with the path and the intended close code, and returns.
- A client that disconnects before its auth message is read is logged as a disconnect at debug, not closed 4401; a still-connected client with a bad or missing token keeps its 4401 and its log level.
- Fix a small underlying auth defect if there is one; stop and report if it needs the auth model, the handshake or the Rust layer.
- Find out whether an open webview reconnects after a daemon restart.

Done when:

- [ ] `Plan.md` lists T65 with its own file, and no other ticket's row changed
- [ ] Navigating into and out of a project produces no traceback in the daemon log
- [ ] No close path in the events router can raise out of the handler
- [ ] A vanished client is logged as a disconnect, not an unauthorized attempt
- [ ] A still-connected client with a bad or missing credential behaves exactly as before
- [ ] The report states why the unauthorized branch was being taken, and what happens to an open webview after a daemon restart
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

## T65 · A disconnected websocket must not raise on close

- CI first: main's T64 runs (Lint, Package, Daemon tests) were green; nothing to fix.
- Plan: T65 added (Phase 5, 1.5 h, no dependencies); 64 tickets, 142 h; critical path unchanged.
- Mechanism: the credential was never read, because the client had already gone. In `desktop/src-tauri/src/events.rs` `connect_once`, `connect_async` races `stop.changed()` in a `select!`; when the app unsubscribes during the handshake (a React effect re-running or unmounting on navigation), Rust drops the half-open socket with no close frame, after uvicorn has accepted. The daemon's `_authenticate` then read `websocket.disconnect`, and its `except (TimeoutError, ValidationError, WebSocketDisconnect, KeyError, RuntimeError): return False` turned that into "bad token"; the handler called `websocket.close(4401)` on the gone socket, which raised `WebSocketDisconnect(1006)` out of the handler — the 1006 in the trace. Once connected, Rust always sends the auth message before checking `stop`, so this window is the only one. Not a stale, spent or missing token.
- Fix (daemon only): `_authenticate` returns None for a disconnect, and the handler logs "event stream client disconnected before authenticating" at debug and returns without closing. Every close (1008, 4401, 4404, 4408, 1001) goes through `_close`, which catches `WebSocketDisconnect`, `RuntimeError` and `OSError` and logs "already gone at close" at debug with `path` and `close_code`. A connected client with a wrong, malformed or late token still gets 4401 and, as before, no log line.
- Underlying defect: none in auth. Rust dropping the socket mid-handshake is harmless now; not changed (Rust layer, out of scope).
- Restart: a restart does not mint a new token; `core/auth.py` `load_or_create_token` reuses `~/.spoolhq/token`. Either way, Rust's `daemon_target` re-reads the port and token before every connection attempt, so an open webview reconnects on its own after the drop (or the 1001 sent on shutdown), with backoff up to 10 s and `since=<last seq>`. Only if the token file were deleted and recreated while the old socket was being replaced could a reconnect see 4401 and stop for good; not observed and not changed.
- Tests (`tests/api/test_events.py`): the navigation regression (connect, drop without auth: no close attempted, debug log naming the path, no ERROR); bad and missing token still 4401 when the close fails; a bad token isn't logged as a disconnect; each of the five close paths with a close that raises as uvicorn's does. The three new failing-close tests fail against the old router.
- Docs: `docs/api.md` auth paragraph. Decisions 514–515.
