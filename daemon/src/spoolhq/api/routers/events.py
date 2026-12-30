"""``/api/projects/{name}/events?since=<seq>``: a project's run-log events, live.

Auth is the first message (``{"type": "auth", "token": …}`` within 5 s; else close
4401), because a browser can't set headers on a WebSocket and a query string ends up in
logs. Browser origins other than ``allowed_origins`` are refused before accept; no
Origin (a non-browser client) is allowed, the token still applies.

Replay without gaps or duplicates: subscribe to the bus first (events queue up), send
the stored events after ``since``, then the queue, skipping what was already sent.

Threading rule: the bus calls the listener on the thread that appended the event (the
run loop's worker, a plan job, a request thread). The listener only hands each event to
the event loop with ``call_soon_threadsafe``; it never awaits, blocks or touches the
socket. Each client has a bounded queue; when it is full the client is dropped with
4408 and reconnects with ``since``, so the run loop never waits on a client.
"""

import asyncio
import hmac
import logging
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from spoolhq.api.schemas.events import AuthMessage, EventEnvelope
from spoolhq.services.projects import is_project, run_data_dir
from spoolhq.services.runs import Event, RunLog, RunRegistry, Subscription

logger = logging.getLogger(__name__)
router = APIRouter()

AUTH_TIMEOUT_S = 5.0
HEARTBEAT_S = 20.0
QUEUE_SIZE = 1000
REPLAY_BATCH = 500
CLOSE_UNAUTHORIZED = 4401
CLOSE_NOT_FOUND = 4404
CLOSE_TOO_SLOW = 4408
CLOSE_GOING_AWAY = 1001


class EventStreams:
    """The open streams, so the daemon can close them all with 1001 on shutdown, and a
    deleted project's with 4404."""

    def __init__(self) -> None:
        self._stops: dict[Callable[[int], None], str] = {}

    def close_all(self) -> None:
        """Thread-safe; each stream closes itself on its own event loop."""
        for stop in list(self._stops):
            stop(CLOSE_GOING_AWAY)

    def close_project(self, project: str) -> None:
        """Thread-safe, like ``close_all``."""
        for stop, name in list(self._stops.items()):
            if name == project:
                stop(CLOSE_NOT_FOUND)

    def add(self, stop: Callable[[int], None], project: str) -> None:
        self._stops[stop] = project

    def discard(self, stop: Callable[[int], None]) -> None:
        self._stops.pop(stop, None)

    @property
    def count(self) -> int:
        """Streams still open (a stream leaves this set as its handler ends)."""
        return len(self._stops)


class _Envelopes:
    """Run log rows → envelopes, caching each run's ticket and attempt numbers."""

    def __init__(self, run_log: RunLog) -> None:
        self._log = run_log
        self._tickets: dict[int, str] = {}
        self._attempts: dict[int, int] = {}

    def __call__(self, event: Event) -> dict[str, Any]:
        if event.run_id not in self._tickets:
            self._tickets[event.run_id] = self._log.get_run(event.run_id).ticket_id
        number = None
        if event.attempt_id is not None:
            if event.attempt_id not in self._attempts:
                self._attempts[event.attempt_id] = self._log.get_attempt(event.attempt_id).number
            number = self._attempts[event.attempt_id]
        envelope = EventEnvelope.of(event, self._tickets[event.run_id], number)
        return envelope.model_dump(mode="json")


async def _authenticate(websocket: WebSocket, token: str) -> bool | None:
    """True or False for the token, or None if the client left before sending one."""
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT_S)
    except (WebSocketDisconnect, RuntimeError):  # RuntimeError: the disconnect was seen
        return None
    except (TimeoutError, KeyError):
        return False
    try:
        message = AuthMessage.model_validate_json(raw)
    except ValidationError:
        return False
    return hmac.compare_digest(message.token.encode(), token.encode())


async def _close(websocket: WebSocket, code: int, reason: str = "") -> None:
    """Close, unless the client has already gone: then there is nobody to tell."""
    try:
        await websocket.close(code=code, reason=reason)
    except (WebSocketDisconnect, RuntimeError, OSError):
        logger.debug(
            "event stream client was already gone at close",
            extra={"path": websocket.url.path, "close_code": code},
        )


@router.websocket("/api/projects/{name}/events")
async def events(websocket: WebSocket, name: str, since: int = 0) -> None:
    state = websocket.app.state
    origin = websocket.headers.get("origin")
    if origin is not None and origin not in state.settings.allowed_origins:
        logger.warning(
            "refused an event stream from another origin", extra={"origin": origin[:200]}
        )
        await _close(websocket, 1008)  # before accept: the handshake gets 403
        return
    await websocket.accept()
    authenticated = await _authenticate(websocket, state.token)
    if authenticated is None:  # e.g. the app unsubscribed mid-handshake: not an auth failure
        logger.debug(
            "event stream client disconnected before authenticating",
            extra={"path": websocket.url.path},
        )
        return
    if not authenticated:
        await _close(websocket, CLOSE_UNAUTHORIZED, "unauthorized")
        return
    try:
        folder = run_data_dir(name, state.settings.projects_dir)
        registry: RunRegistry = state.runs
        runs = registry.open(folder) if is_project(name, state.settings.projects_dir) else None
    except Exception:  # an invalid name, or a run log that won't open
        runs = None
    if runs is None:
        await _close(websocket, CLOSE_NOT_FOUND, "unknown project")
        return
    await _stream(websocket, name, runs.run_log, runs.bus.subscribe, since)


async def _stream(
    websocket: WebSocket,
    project: str,
    run_log: RunLog,
    subscribe: Callable[..., Subscription],
    since: int,
) -> None:
    streams: EventStreams = websocket.app.state.streams
    registry: RunRegistry = websocket.app.state.runs
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Event] = asyncio.Queue(QUEUE_SIZE)
    too_slow, stop = asyncio.Event(), asyncio.Event()

    def put(event: Event) -> None:  # on the event loop
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            too_slow.set()

    def listener(subscription: Subscription) -> None:  # on the publishing thread
        while (event := subscription.get(timeout=0)) is not None:
            loop.call_soon_threadsafe(put, event)
        if subscription.lagged:
            loop.call_soon_threadsafe(too_slow.set)

    stop_code = CLOSE_GOING_AWAY

    def request_stop(code: int) -> None:
        nonlocal stop_code
        stop_code = code
        loop.call_soon_threadsafe(stop.set)

    envelopes = _Envelopes(run_log)
    streams.add(request_stop, project)
    if registry.gone(project):  # deleted before this stream was in the list
        request_stop(CLOSE_NOT_FOUND)
    subscription = subscribe(notify=listener)
    sender = asyncio.create_task(_send(websocket, run_log, envelopes, queue, since))
    closed = asyncio.create_task(_until_disconnect(websocket))
    slow, stopping = asyncio.create_task(too_slow.wait()), asyncio.create_task(stop.wait())
    gone = False
    try:
        await asyncio.wait({sender, closed, slow, stopping}, return_when=asyncio.FIRST_COMPLETED)
        gone = closed.done()
    finally:
        subscription.close()
        for task in (sender, closed, slow, stopping):
            task.cancel()
        await asyncio.gather(sender, closed, slow, stopping, return_exceptions=True)
        streams.discard(request_stop)  # last: nothing is left to wait on after it
    if sender.done() and not sender.cancelled() and sender.exception() is not None:
        logger.warning("event stream failed", extra={"error": type(sender.exception()).__name__})
    code = CLOSE_TOO_SLOW if too_slow.is_set() else stop_code if stop.is_set() else None
    if code is not None and not gone:
        await _close(websocket, code, "too_slow" if code == CLOSE_TOO_SLOW else "")


async def _send(
    websocket: WebSocket,
    run_log: RunLog,
    envelopes: _Envelopes,
    queue: "asyncio.Queue[Event]",
    since: int,
) -> None:
    last = since
    while True:  # replay from SQLite
        batch = await asyncio.to_thread(run_log.events_since, last, None, REPLAY_BATCH)
        if not batch:
            break
        for message in await asyncio.to_thread(_convert, envelopes, batch):
            await websocket.send_json(message)
        last = batch[-1].id
    while True:  # then live, skipping what the replay already sent
        try:
            event = await asyncio.wait_for(queue.get(), HEARTBEAT_S)
        except TimeoutError:
            await websocket.send_json({"type": "ping"})
            continue
        if event.id <= last:
            continue
        await websocket.send_json(await asyncio.to_thread(envelopes, event))
        last = event.id


def _convert(envelopes: _Envelopes, batch: list[Event]) -> list[dict[str, Any]]:
    return [envelopes(event) for event in batch]


async def _until_disconnect(websocket: WebSocket) -> None:
    """Returns when the client goes away (clients send nothing after auth)."""
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass
