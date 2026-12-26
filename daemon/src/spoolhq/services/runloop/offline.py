"""Whether the agent could run the project's checks at all (T128): a lint or test command
whose every run failed because a package couldn't be found or fetched checked nothing. It is
a warning for a person, never a verdict."""

import re

from spoolhq.services.gates.output import failing_tests
from spoolhq.services.runloop.withdrawals import one_line

SHAPES = (
    # cargo, and curl inside it
    "no matching package named",
    "failed to download",
    "Could not resolve host",
    "you're using offline mode",
    # uv
    "wasn't found in the cache",
    # pnpm
    "ERR_PNPM_NO_OFFLINE_TARBALL",
)
LINE_CHARS = 300
_SOURCE = re.compile(r"\s*(?:\d+\s*)?\|")
"""A line of the project's own code, as rustc and ruff quote it."""


def missing_package(output: str) -> str | None:
    """The first line of a failed command's ``output`` that says a package couldn't be found
    or fetched, cut. None when a test failed: then the packages were there, and the text is
    the test's own."""
    for line in output.splitlines():
        if any(shape in line for shape in SHAPES) and not _SOURCE.match(line):
            return None if failing_tests(output) else one_line(line, LINE_CHARS)
    return None


def runs_command(ran: str, command: str) -> bool:
    """Whether the shell text ``ran`` runs ``command``, also inside ``bash -lc '…'``; ``just
    test`` is not ``just test-unit``."""
    return re.search(rf"(?<![\w-]){re.escape(command)}(?![\w:-])", ran) is not None


def offline_warning(command: str) -> str:
    return f"The agent couldn't run {command}: its packages weren't available offline"
