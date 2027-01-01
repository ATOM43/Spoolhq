"""What an audit looks at, and what its parts share while it goes on."""

import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from spoolhq.services.audit.model import Finding, Part
from spoolhq.services.gates import Sandbox
from spoolhq.services.git import GitError, run_git_bytes
from spoolhq.services.projects import Project

MAX_FILE_BYTES = 20_000_000
"""A larger file isn't read; the number of them is in the report."""
CHUNK_BYTES = 30_000_000


class Stopped(Exception):
    """The audit was cancelled."""


class NotMeasured(Exception):
    """A part can't be measured here; the message says why."""


class Failed(Exception):
    """Measuring a part went wrong; the message says why."""


@dataclass(frozen=True)
class File:
    path: str
    """With ``\\xff`` for a byte that isn't UTF-8."""
    blob: str
    size: int


@dataclass
class Look:
    worktree: Path
    """A detached worktree of ``commit``; nothing else uses it."""
    commit: str
    settings: Project
    run_data: Path
    home: Path
    """The SpoolHQ home."""
    sandbox: Sandbox
    refused: str | None = None
    """Why none of the project's commands may run."""
    cancel: threading.Event = field(default_factory=threading.Event)
    secrets: set[str] = field(default_factory=set, repr=False)
    """Every value that the secret scan found: to compare, and to keep them out of the report."""
    has_tests: bool | None = None
    """Whether there is a test file; None when the files weren't read."""
    done: dict[str, Part] = field(default_factory=dict)
    """The parts so far."""

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Stopped

    @cached_property
    def files(self) -> list[File]:
        """The commit's files, without links and submodules."""
        args = ["ls-tree", "-r", "-l", "-z", "--full-tree", self.commit]
        found = []
        for entry in run_git_bytes(args, self.worktree, stdin=b"").split(b"\0"):
            meta, _, name = entry.partition(b"\t")
            if meta.startswith(b"100"):
                _, _, blob, size = meta.decode("ascii").split()
                found.append(File(name.decode("utf-8", "backslashreplace"), blob, int(size)))
        return sorted(found, key=lambda file: file.path)

    def read(self) -> Iterator[tuple[File, bytes]]:
        """Each text file and its content as it was committed: from git and not from the disk,
        where line endings, filters and a name can make it another one."""
        chunk: list[File] = []
        for file in self.files:
            if file.size > MAX_FILE_BYTES:
                continue
            if chunk and sum(f.size for f in chunk) + file.size > CHUNK_BYTES:
                yield from self._contents(chunk)
                chunk = []
            chunk.append(file)
        yield from self._contents(chunk)

    def _contents(self, files: list[File]) -> Iterator[tuple[File, bytes]]:
        self.check_cancel()
        asked = "".join(f"{file.blob}\n" for file in files).encode("ascii")
        data = run_git_bytes(["cat-file", "--batch"], self.worktree, stdin=asked)
        at = 0
        for file in files:
            end = data.index(b"\n", at)
            if data[at:end].split()[1:] != [b"blob", str(file.size).encode("ascii")]:
                raise GitError("git couldn't read a file of the commit")
            content = data[end + 1 : end + 1 + file.size]
            at = end + file.size + 2
            if b"\0" not in content:
                yield file, content


@dataclass
class Measured:
    """What a part found; ``part`` has only what the part itself knows."""

    findings: Iterable[Finding] = ()
    numbers: dict[str, int | float] = field(default_factory=dict)
    part: dict[str, object] = field(default_factory=dict)
    """Other fields of ``Part``."""
