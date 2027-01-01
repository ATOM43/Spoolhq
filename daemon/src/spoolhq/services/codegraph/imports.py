"""Which file of a repository imports which, from a Graphify graph of its own.

The graph behind the code map can't say: clustering makes it undirected, so of two files that
import each other one direction is lost. ``--no-cluster`` writes the raw edges. Of those only an
edge to a file counts: one to a symbol leads to where the symbol is defined, also when another
file re-exports it. See ``docs/audit.md#import-cycles``.
"""

import json
import shutil
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from spoolhq.services.codegraph import cache, tool
from spoolhq.services.codegraph.download import IsStopped, Say
from spoolhq.services.codegraph.errors import GraphifyError, NoCodeMap

Edge = tuple[str, str]
LANGUAGES = (
    *(".py", ".pyi"),
    *(".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"),
)
"""The endings of the files whose imports were checked against the code."""
MAX_BYTES = 500_000_000
_RELATIONS = {"imports", "imports_from", "re_exports"}


def _text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    return value.replace("\\", "/") if isinstance(value, str) else ""


def _name(path: str) -> str:
    return path.rpartition("/")[2]


def _dicts(graph: dict[str, Any], key: str) -> list[dict[str, Any]]:
    found = graph.get(key)
    return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []


def edges_of(graph: dict[str, Any]) -> set[Edge]:
    """Each file and a file that it imports when it is loaded. Left out: imports for types only
    and ``from package import module``, which Graphify also counts as an import of the package's
    ``__init__.py``; it is one only when the same line imports a symbol."""
    nodes = {_text(node, "id"): node for node in _dicts(graph, "nodes")}
    files = {
        key: path
        for key, node in nodes.items()
        if (path := _text(node, "source_file")) and _name(path) == _name(_text(node, "label"))
    }
    imports = [edge for edge in _dicts(graph, "edges") if edge.get("relation") in _RELATIONS]
    symbols = {
        (_text(edge, "source"), _text(edge, "source_location"))
        for edge in imports
        if (target := _text(edge, "target")) not in files
        and _text(nodes.get(target, {}), "source_file")
    }
    found = set()
    for edge in imports:
        source = files.get(_text(edge, "source"), "")
        target = files.get(_text(edge, "target"), "")
        if not source or not target or source == target or edge.get("type_only"):
            continue
        package = _name(target) == "__init__.py" and edge["relation"] == "imports_from"
        line = (_text(edge, "source"), _text(edge, "source_location"))
        if package and edge.get("context") == "import" and line not in symbols:
            continue
        found.add((source, target))
    return found


def import_edges(
    source: Path,
    workspace: Path,
    home: Path,
    *,
    say: Say = cache._silent,
    stopped: IsStopped = lambda: False,
) -> set[Edge]:
    """The imports between the files of ``source``, from a new full graph, whatever the project's
    cache holds. Raises like ``refresh``."""
    with cache.locked(workspace, home, say, stopped) as (program, folder):
        work = folder / f"{cache._TMP}{uuid.uuid4().hex}"
        work.mkdir()
        try:
            extract = ["extract", str(source), "--code-only", "--out", str(work)]
            command = cache._command(program, source, work, home)
            extract += ["--force", "--no-cluster"]
            tool.run(command, extract, cwd=work, timeout=tool.FULL_TIMEOUT_S, stopped=stopped)
            return edges_of(_read(work))
        except GraphifyError as exc:
            raise NoCodeMap(str(exc)) from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _read(work: Path) -> dict[str, Any]:
    path = work / cache.OUT / "graph.json"
    # A link in its output could point at any file of the user's.
    if any(link.is_symlink() for link in (path, path.parent)) or not path.is_file():
        raise GraphifyError("graphify wrote no graph.json")
    if path.stat().st_size > MAX_BYTES:
        raise GraphifyError("the graph is too large to read")
    try:
        graph = json.loads(path.read_bytes())
    except (ValueError, RecursionError) as exc:
        raise GraphifyError("graphify wrote a graph.json that can't be read") from exc
    return graph if isinstance(graph, dict) else {}


def in_languages(paths: Iterable[str]) -> set[str]:
    return {path for path in paths if path.endswith(LANGUAGES)}
