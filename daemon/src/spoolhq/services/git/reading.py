"""Looking at a repository that the user hasn't opened yet (T140): git runs nothing that the
folder's own config names. ``status`` would run its clean filters, and reading an object that
is missing would fetch it with its ssh command. Hooks and fsmonitor never run anyway.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from spoolhq.services.git.runner import READING, run_git

_NO_NETWORK = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
_OFF = {"clean": "", "smudge": "", "process": "", "required": "false"}


@contextmanager
def only_reading(repo: Path) -> Iterator[None]:
    """Every git call of this thread in the block runs nothing from ``repo``."""
    token = READING.set(_NO_NETWORK)
    try:
        READING.set({**_NO_NETWORK, **_filters_off(repo)})
        yield
    finally:
        READING.reset(token)


def _filters_off(repo: Path) -> dict[str, str]:
    """The repository's own filters switched off; the user's, like a global Git LFS, stay. In
    the environment, since a filter's name may have a ``=``, which ``-c`` can't take.

    shortcut: a changed-looking file of such a filter may show as changed, until the repo's
    filters are known to be the user's."""
    args = ["config", "--null", "--show-scope", "--get-regexp", r"^filter\."]
    listed = run_git(args, repo).stdout.split("\0")
    names = {
        entry.partition("\n")[0].removeprefix("filter.").rpartition(".")[0]
        for scope, entry in zip(listed[::2], listed[1::2], strict=False)
        if scope in ("local", "worktree")
    }
    values = [(f"filter.{name}.{key}", value) for name in names for key, value in _OFF.items()]
    before = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    env = {"GIT_CONFIG_COUNT": str(before + len(values))}
    for number, (key, value) in enumerate(values, start=before):
        env |= {f"GIT_CONFIG_KEY_{number}": key, f"GIT_CONFIG_VALUE_{number}": value}
    return env
