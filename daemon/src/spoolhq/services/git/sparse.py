"""A ticket's worktree without the plan (T157): git's sparse checkout keeps ``.spoolhq/`` away
from the disk, while the index and every commit have it.

The pattern file lies in the worktree's own folder inside the repository's git folder, which
agents can't write, and the options are on the command line, so no git config changes. This
module only reads and writes that file; ``plan_folder.py`` runs the git commands. See
``docs/git.md#a-worktree-without-the-plan``.
"""

import os
from collections.abc import Sequence
from pathlib import Path

PLAN_DIR = ".spoolhq"
"""A plan in the repository lies in this folder of it."""
FIRST_LINE = "# SpoolHQ"
PATTERNS = f"{FIRST_LINE}\n/*\n!/{PLAN_DIR}/\n"
OPTIONS = ("-c", "core.sparseCheckout=true", "-c", "core.sparseCheckoutCone=false")
# Not `add`: with the options it fails on a new file in the folder.
WRITING = frozenset(
    (
        "checkout",
        "switch",
        "restore",
        "reset",
        "merge",
        "read-tree",
        "stash",
        "rebase",
        "cherry-pick",
    )
)
_MAX_BYTES = 64 * 1024


def own_git_folder(worktree: Path) -> Path | None:
    """The folder git keeps for this linked worktree, read from its ``.git`` file; None for a
    main checkout or when the file leads nowhere."""
    try:
        with (worktree / ".git").open("rb") as file:
            text = os.fsdecode(file.read(_MAX_BYTES)).rstrip("\r\n")
        folder = worktree / text.removeprefix("gitdir: ")
        return folder if text.startswith("gitdir: ") and folder.is_dir() else None
    except (OSError, ValueError):  # a folder, no permission, no path at all
        return None


def hides_plan(worktree: Path) -> bool:
    """Whether SpoolHQ keeps the plan away from ``worktree``'s disk."""
    folder = own_git_folder(worktree)
    if folder is None:
        return False
    try:
        with (folder / "info" / "sparse-checkout").open("rb") as file:
            return file.readline(_MAX_BYTES).rstrip() == FIRST_LINE.encode()
    except OSError:
        return False


def write_patterns(worktree: Path) -> None:
    """From now on ``worktree`` hides the plan. OSError when that can't be written."""
    folder = own_git_folder(worktree)
    if folder is None:
        raise FileNotFoundError(f"cannot find the git folder of {worktree}")
    (folder / "info").mkdir(exist_ok=True)
    (folder / "info" / "sparse-checkout").write_text(PATTERNS, encoding="utf-8", newline="\n")


def sparse_options(arguments: Sequence[str], cwd: Path) -> tuple[str, ...]:
    """``OPTIONS`` for a command that writes a worktree which hides the plan, else none."""
    rest = list(arguments)
    while rest and rest[0].startswith("-"):  # options of git itself, before the subcommand
        del rest[: 2 if rest[0] == "-c" else 1]
    return OPTIONS if rest and rest[0] in WRITING and hides_plan(cwd) else ()
