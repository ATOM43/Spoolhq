"""Reading a file from a repository SpoolHQ doesn't trust.

Shared by ``services.creation`` (inspect) and ``services.context`` (the prompt's repo
docs), which may not import each other. A symlink is never followed, so a committed
link can't pull a file from outside the repository, and at most ``MAX_READ_BYTES`` are read.
"""

from pathlib import Path

MAX_READ_BYTES = 1_000_000


def read_repo_text(path: Path) -> str | None:
    """The first ``MAX_READ_BYTES`` of ``path`` as UTF-8 (bad bytes replaced); ``None``
    when it is a symlink or not a regular file."""
    if path.is_symlink() or not path.is_file():
        return None
    with path.open("rb") as file:
        return file.read(MAX_READ_BYTES).decode("utf-8", errors="replace")


DOC_ENDINGS = (".md", ".rst", ".txt")


def is_doc(path: str) -> bool:
    """Whether the repository's file ``path`` is documentation and no code."""
    lower = path.casefold()
    return lower.endswith(DOC_ENDINGS) or lower.startswith("docs/")
