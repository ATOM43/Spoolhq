"""A fresh, empty data directory for each gate that starts the application (T96), and in the
acceptance gate for each start and each command case (T177).

The directory is made in the system's temp folder, outside the worktree, so it is never
committed and never dirties the tree; its path goes to the app in ``SPOOLHQ_DATA_DIR``
(the template contract, ``docs/templates.md``) and it is removed afterwards,
however that ends. The worktree's own data is never read, reset or deleted.
"""

import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

DATA_DIR_VAR = "SPOOLHQ_DATA_DIR"
OWN_DATA_DIRS = (
    f"data directory: each start of the app and each command case had its own {DATA_DIR_VAR}, "
    "new and empty at the start"
)
"""The line the acceptance gate's output has instead of ``data_dir_line``."""


@contextmanager
def fresh_data_dir(env: Mapping[str, str]) -> Iterator[tuple[dict[str, str], Path]]:
    """``env`` with ``SPOOLHQ_DATA_DIR`` set to a new, empty directory, and that directory;
    removed on exit, including on an exception."""
    # shortcut: a file a leftover process still holds (Windows) is left in the temp folder
    # rather than failing the gate; the process tree is stopped before this exits.
    with tempfile.TemporaryDirectory(prefix="spoolhq-data-", ignore_cleanup_errors=True) as path:
        yield {**env, DATA_DIR_VAR: path}, Path(path)


def data_dir_line(path: Path) -> str:
    """The line a gate's output names its data directory with."""
    return f"data directory: {DATA_DIR_VAR}={path} (new and empty at the start)"


def is_empty(path: Path) -> bool:
    return not any(path.iterdir())


def ignored_reason(write: str, path: Path) -> str:
    """Why the acceptance gate is ``not_checked`` when the app ignored the variable."""
    return (
        f"not checked: the project does not keep its state under {DATA_DIR_VAR}, so case "
        f"results are not repeatable: `{write}` succeeded but {path} stayed empty. Make the "
        f"app keep its database and other state in the directory {DATA_DIR_VAR} names when "
        "it is set (docs/templates.md, the template contract)"
    )
