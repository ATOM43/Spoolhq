"""A network outage pauses a run (T158): whether a failure was one, and how long to wait.

``reach`` runs a remote git command and ``provider_lost`` looks at an agent's error: only
then is the other side asked, with one request that carries no login. No error text is read
for it. ``ending`` counts the tries on the run and says when the next one comes;
``pausing.py`` records it where no attempt runs. See ``docs/run-loop.md#network-outage``.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

import httpx

from spoolhq.services.agents import AgentRunner
from spoolhq.services.agents.address import provider_url
from spoolhq.services.endpoints import is_loopback
from spoolhq.services.git import RemoteError, github_repo
from spoolhq.services.runloop.model import Agents, Ending, EndKind, RunLoopError
from spoolhq.services.runloop.resume import RESUME_DELAY
from spoolhq.services.runs import Outage, RunLog, record_outage, run_outage

logger = logging.getLogger(__name__)

WAITS = tuple(timedelta(minutes=minutes) for minutes in (1, 5, 15, 30))
"""Before each next try, the last repeated; the timer's ``RESUME_DELAY`` is part of them."""
MOST_TRIES = 25
"""With ``WAITS`` about 12 hours of an awake computer. The clock doesn't count: it goes on
while the computer sleeps."""
ANSWER_S = 10.0
GITHUB, GITHUB_API = "github.com", "api.github.com"
AWAY = "{host} can't be reached now. Check the connection and start again"
Source = Literal["github", "api", "agent"]
transport: httpx.BaseTransport | None = None
"""None is the real network; tests put a fake one here."""


class OutageError(RunLoopError):
    """``host`` can't be reached. Its text is for a start by hand, which is refused with it."""

    def __init__(self, host: str, source: Source, error: str) -> None:
        super().__init__(AWAY.format(host=host))
        self.host, self.source = host, source
        self.error = error
        """What the ticket is blocked with when the outage lasts too long."""

    def saying(self, error: str) -> "OutageError":
        return OutageError(self.host, self.source, error)


def unreachable(url: str) -> bool:
    """Whether ``url`` gives no answer in time, or one that says to come back later (a 5xx or
    429). Asked without any login; what can't be asked at all is no outage."""
    answers: list[bool] = []

    def ask() -> None:
        try:
            with (
                # An auth of its own, so none comes from the URL or a .netrc.
                httpx.Client(
                    auth=lambda request: request, timeout=ANSWER_S, transport=transport
                ) as client,
                client.stream("GET", url, follow_redirects=False) as response,
            ):
                answers.append(response.status_code == 429 or response.status_code >= 500)
        except httpx.HTTPError:
            answers.append(True)
        except Exception as exc:  # noqa: BLE001 - such as a proxy setting httpx can't use
            logger.warning("cannot ask whether it was an outage: %s", type(exc).__name__)
            answers.append(False)

    # httpx's timeout is for each step and leaves the name lookup out; this one is for all.
    thread = threading.Thread(target=ask, name="spoolhq-outage", daemon=True)
    thread.start()
    thread.join(ANSWER_S)
    return answers[0] if answers else True


def reach[T](remote: str, call: Callable[[], T]) -> T:
    """``call``, which runs a git command on the GitHub URL ``remote``. When that fails: an
    OutageError if GitHub is away; else once more, since the network may just have come back,
    and what fails then is a refusal."""
    try:
        return call()
    except RemoteError as exc:
        repo = f"https://{GITHUB}/{github_repo(remote)}.git"
        if unreachable(f"{repo}/info/refs?service=git-upload-pack"):
            raise OutageError(GITHUB, "github", str(exc)) from exc
    return call()


def provider_lost(runner: AgentRunner, error: str) -> OutageError | None:
    """The outage that ended ``runner``'s agent with ``error``, or None. A server on this
    machine is never asked."""
    parts = urlsplit(provider_url(runner) or "")
    if not parts.hostname or is_loopback(parts.hostname):
        return None
    root = f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}/"
    return OutageError(parts.hostname, "agent", error) if unreachable(root) else None


def any_provider_lost(agents: Agents, error: str) -> OutageError | None:
    """As ``provider_lost``, for a check that doesn't say which role it was."""
    runners = [agents.planner, agents.implementer, agents.reviewer]
    urls: set[str | None] = set()
    for runner in filter(None, runners):
        if (url := provider_url(runner)) not in urls:
            urls.add(url)
            if lost := provider_lost(runner, error):
                return lost
    return None


def ending(run_log: RunLog, run_id: int, away: OutageError, now: datetime) -> Ending:
    """Pause the run until its next try, or block its ticket when more than
    ``MOST_TRIES`` in a row failed. Every kind of outage counts together, until ``over`` says
    that one got through."""
    before = run_outage(run_log, run_id)
    since = now if before is None else datetime.fromisoformat(before.since)
    tries = 1 if before is None else before.tries + 1
    if tries > MOST_TRIES:
        record_outage(run_log, run_id, f"no connection to {away.host} for too long", None)
        return Ending(EndKind.BLOCKED, away.error)
    at = since.astimezone()  # the user's own time, as in the app
    reason = f"no connection to {away.host} since {at:%H:%M}; try {tries}"
    outage = Outage(since.isoformat(), tries, away.host, away.source)
    record_outage(run_log, run_id, reason, outage)
    return Ending(EndKind.PAUSED, reason, now + WAITS[min(tries, len(WAITS)) - 1] - RESUME_DELAY)


def over(run_log: RunLog, run_id: int, source: Source) -> None:
    """A try got through to ``source``: the run's next outage counts from the start. One that
    another source is in goes on: GitHub's answer says nothing about the model's provider."""
    outage = run_outage(run_log, run_id)
    if outage is not None and outage.source == source:
        record_outage(run_log, run_id, f"{outage.host} can be reached again", None)
