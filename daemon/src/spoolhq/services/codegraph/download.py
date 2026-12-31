"""Getting the Graphify program, once for all projects (docs/codegraph.md#the-download).

Over HTTPS from GitHub only, without any login, never more bytes than the table says, and
moved into place only when its size and SHA-256 are the table's. A lock lets one download
run at a time; the others wait for it.
"""

import hashlib
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from spoolhq.core.daemon_lock import DaemonLock, LockHeld, acquire_lock
from spoolhq.services.codegraph.errors import NoCodeMap, Stopped
from spoolhq.services.codegraph.program import FOLDER, Program, megabytes, programs

logger = logging.getLogger(__name__)

TOTAL_S = 300.0
"""For everything: waiting for another download, the redirects and the bytes."""
QUIET_S = 10.0
"""The longest silence of the server, so also how long a cancel can take."""
MAX_REDIRECTS = 5
LOCK = "lock"
_POLL_S = 0.2

Say = Callable[[str], None]
"""Shows a line where the run, the planning or the review shows its current step."""
IsStopped = Callable[[], bool]


class DownloadError(Exception):
    """Why the program couldn't be fetched."""


def ready_program(home: Path, say: Say, stopped: IsStopped) -> Program:
    """The newest program, checked and fetched if needed; an older one that is still intact
    when that fails. Raises NoCodeMap, or Stopped."""
    known = programs(home)
    if not known:
        raise NoCodeMap("no code map on this system yet")
    newest, *older = known
    if newest.intact():
        return newest
    say(f"getting {newest.title} ({megabytes(newest.asset.size)}), once")
    try:
        _get(newest, home / FOLDER, stopped)
        return newest
    except (DownloadError, OSError, httpx.HTTPError, httpx.InvalidURL) as exc:
        why = f"Graphify couldn't be downloaded ({_reason(exc)})"
    for program in older:
        if program.intact():
            say(f"using {program.title}: {why}")
            return program
    raise NoCodeMap(why)


def _reason(exc: Exception) -> str:
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror  # without the path
    return str(exc) or type(exc).__name__


def _get(program: Program, root: Path, stopped: IsStopped) -> None:
    deadline = time.monotonic() + TOTAL_S
    folder = program.path.parent
    for path in (root.parent.parent, root.parent, root, folder):  # from the SpoolHQ home down
        path.mkdir(mode=0o700, exist_ok=True)
    with _lock(root / LOCK, deadline, stopped):
        if program.intact():
            return  # another project fetched it meanwhile
        program.path.unlink(missing_ok=True)  # changed after its download
        part = folder / f"{program.path.name}.part"
        part.unlink(missing_ok=True)  # left by a crash
        try:
            _fetch(program, part, deadline, stopped)
            part.chmod(0o700)
            os.replace(part, program.path)
        finally:
            part.unlink(missing_ok=True)
    logger.info("fetched %s", program.url)


def _lock(path: Path, deadline: float, stopped: IsStopped) -> DaemonLock:
    while True:
        try:
            return acquire_lock(path)
        except LockHeld:
            _check(deadline, stopped)
            time.sleep(_POLL_S)


def _check(deadline: float, stopped: IsStopped) -> None:
    if stopped():
        raise Stopped
    if time.monotonic() > deadline:
        raise DownloadError(f"it took more than {TOTAL_S / 60:.0f} minutes")


def _allowed(url: httpx.URL) -> bool:
    ours = url.host == "github.com" or url.host.endswith(".githubusercontent.com")
    return ours and url.scheme == "https" and url.port is None and not url.userinfo


def _client() -> httpx.Client:
    return httpx.Client(timeout=QUIET_S, follow_redirects=False)


def _fetch(program: Program, part: Path, deadline: float, stopped: IsStopped) -> None:
    """Write the program to ``part``; DownloadError unless it is exactly the table's."""
    url = httpx.URL(program.url)
    with _client() as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check(deadline, stopped)
            if not _allowed(url):
                raise DownloadError(f"refused an address that isn't GitHub's: {url.host}")
            # As it is: compressed bytes would have another size.
            with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                if response.next_request is not None:
                    url = response.next_request.url
                    continue
                if response.status_code != httpx.codes.OK:
                    raise DownloadError(f"GitHub answered {response.status_code}")
                _save(response, program, part, deadline, stopped)
                return
    raise DownloadError("too many redirects")


def _save(
    response: httpx.Response, program: Program, part: Path, deadline: float, stopped: IsStopped
) -> None:
    digest, size, expected = hashlib.sha256(), 0, program.asset.size
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with open(os.open(part, flags, 0o600), "wb") as file:
        for chunk in response.iter_raw():
            _check(deadline, stopped)
            size += len(chunk)
            if size > expected:
                raise DownloadError(f"more than the expected {expected} bytes came")
            digest.update(chunk)
            file.write(chunk)
    if size != expected:
        raise DownloadError(f"{size} of {expected} bytes came")
    if digest.hexdigest() != program.asset.sha256:
        raise DownloadError("its SHA-256 is wrong")
