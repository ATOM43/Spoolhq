"""The project's Graphify cache, outside the repository, and refreshing the map from it.

``<workspace>/.spoolhq/codegraph/`` holds ``current.json`` (``{"build": "b-…",
"version": "0.9.92-1"}``) and the build it names, a ``graphify-out/`` folder with
Graphify's content-hash cache, ``graph.json`` and ``GRAPH_REPORT.md``. A refresh copies
the current build to a ``tmp-…`` folder, runs Graphify there with ``--out`` (so it writes
nothing into the checkout), renames the folder to a new ``b-…`` build and only then
replaces ``current.json`` (``os.replace``, atomic). A crash at any point leaves the
previous build and pointer as they were; leftover folders are removed next time.
"""

import json
import logging
import os
import shutil
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from spoolhq.core.daemon_lock import LockHeld, acquire_lock
from spoolhq.core.repo_files import read_repo_text
from spoolhq.services.codegraph import sandbox, tool
from spoolhq.services.codegraph.download import IsStopped, Say, ready_program
from spoolhq.services.codegraph.errors import GraphifyError, NoCodeMap, Stopped
from spoolhq.services.codegraph.program import Program, remove_older
from spoolhq.services.codegraph.report import summary

logger = logging.getLogger(__name__)

CACHE_DIR = ".spoolhq/codegraph"
POINTER = "current.json"
LOCK = "lock"
OUT = "graphify-out"
REPORT = "GRAPH_REPORT.md"
MAPPING = "mapping the code"
"""The line that says the program is there and the map is being made."""
_BUILD, _TMP = "b-", "tmp-"


@dataclass(frozen=True)
class CodeMap:
    text: str
    """The report's summary (see ``report.summary``); untrusted, from the repository."""
    kind: Literal["full", "update"]
    seconds: float


def cache_dir(workspace: Path) -> Path:
    return workspace / CACHE_DIR


def _silent(line: str) -> None:
    pass


def refresh(
    source: Path,
    workspace: Path,
    home: Path,
    *,
    say: Say = _silent,
    stopped: IsStopped = lambda: False,
) -> CodeMap:
    """Build or update the code map of ``source`` with the project's cache and the Graphify
    in the SpoolHQ ``home``, fetched if needed. Raises NoCodeMap with the reason, or Stopped."""
    with locked(workspace, home, say, stopped) as (program, folder):
        built = _refresh(program, source, folder, home, stopped)
    remove_older(program)
    return built


@contextmanager
def locked(
    workspace: Path, home: Path, say: Say, stopped: IsStopped
) -> Iterator[tuple[Program, Path]]:
    """The program and the cache's folder, which nothing else uses in the block. NoCodeMap also
    for an OSError in it."""
    program = ready_program(home, say, stopped)
    folder = cache_dir(workspace)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        lock = acquire_lock(folder / LOCK)
    except LockHeld:
        raise NoCodeMap("the code graph cache is in use by another run") from None
    except OSError as exc:
        raise NoCodeMap(f"the code graph cache can't be written: {exc.strerror}") from exc
    with lock:
        say(MAPPING)
        try:
            yield program, folder
        except OSError as exc:
            raise NoCodeMap(f"the code graph cache can't be written: {exc.strerror}") from exc


def _refresh(
    program: Program, source: Path, folder: Path, home: Path, stopped: IsStopped
) -> CodeMap:
    start = time.monotonic()
    current = _current(folder, program.release.id)
    _remove_unused(folder, keep=current)
    kind: Literal["full", "update"] = "update" if current else "full"
    work = folder / f"{_TMP}{uuid.uuid4().hex}"
    try:
        if current:
            shutil.copytree(folder / current, work, symlinks=True)  # Graphify's, so not followed
        text = _build(program, source, work, home, stopped, full=not current)
    except (GraphifyError, OSError) as exc:
        shutil.rmtree(work, ignore_errors=True)
        if not current:
            raise NoCodeMap(str(exc)) from exc
        logger.warning("code graph update failed, rebuilding from scratch: %s", exc)
        _drop(folder)
        return _refresh(program, source, folder, home, stopped)
    except (Stopped, NoCodeMap):  # not the cache's fault: it stays
        shutil.rmtree(work, ignore_errors=True)
        raise
    try:
        _save(folder, work, program.release.id)
    except OSError as exc:
        logger.warning("cannot save the code graph cache: %s", exc)
    built = CodeMap(summary(text), kind, time.monotonic() - start)
    logger.info("code map: %s build in %.1f s, %d characters", kind, built.seconds, len(built.text))
    return built


def _build(
    program: Program, source: Path, work: Path, home: Path, stopped: IsStopped, *, full: bool
) -> str:
    """``extract`` (incremental against ``work``'s cache unless ``full``), then
    ``cluster-only`` for the report, which it returns; the whole build within the timeout."""
    work.mkdir(parents=True, exist_ok=True)
    command = _command(program, source, work, home)
    timeout = tool.FULL_TIMEOUT_S if full else tool.UPDATE_TIMEOUT_S
    deadline = time.monotonic() + timeout
    extract = ["extract", str(source), "--code-only", "--out", str(work)]
    extract += ["--force"] if full else []  # a full build skips Graphify's own cache
    tool.run(command, extract, cwd=work, timeout=timeout, stopped=stopped)
    cluster = ["cluster-only", str(work), "--no-label", "--no-viz"]
    left = deadline - time.monotonic()
    tool.run(command, cluster, cwd=work, timeout=left, stopped=stopped)
    # A link in its output could point at any file of the user's.
    linked = (work / OUT).is_symlink()
    text = None if linked else read_repo_text(work / OUT / REPORT)
    if text is None:
        raise GraphifyError(f"graphify wrote no {OUT}/{REPORT}")
    return text


def _command(program: Program, source: Path, work: Path, home: Path) -> list[str]:
    if sys.platform == "linux":
        return sandbox.wrapped(program.path, source, work, home)
    return [str(program.path)]  # shortcut: no sandbox on macOS (T119) and Windows


def _current(folder: Path, version: str) -> str | None:
    """The current build's folder name; None without one, or for another version's cache."""
    try:
        pointer = json.loads((folder / POINTER).read_text(encoding="utf-8"))
        build, built_by = str(pointer["build"]), str(pointer["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not build.startswith(_BUILD) or not (folder / build / OUT).is_dir():
        return None
    if built_by != version:
        logger.info("code graph cache is from graphify %s; rebuilding with %s", built_by, version)
        _drop(folder)
        return None
    return build


def _save(folder: Path, work: Path, version: str) -> None:
    build = f"{_BUILD}{uuid.uuid4().hex}"
    work.rename(folder / build)
    staged = folder / f"{POINTER}.{uuid.uuid4().hex}.tmp"
    staged.write_text(json.dumps({"build": build, "version": version}), encoding="utf-8")
    os.replace(staged, folder / POINTER)
    _remove_unused(folder, keep=build)


def _drop(folder: Path) -> None:
    """Delete the cache: the pointer, then every build."""
    (folder / POINTER).unlink(missing_ok=True)
    _remove_unused(folder, keep=None)


def _remove_unused(folder: Path, keep: str | None) -> None:
    for path in folder.iterdir() if folder.is_dir() else ():
        if path.name != keep and path.name.startswith((_BUILD, _TMP, POINTER + ".")):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
