"""Which file imports which, from Graphify's raw graph. The two fixtures are what Graphify
0.9.92 wrote for small projects, without the fields that nobody reads."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.core.daemon_lock import acquire_lock
from spoolhq.services.codegraph import NoCodeMap, cache_dir, import_edges, in_languages
from spoolhq.services.codegraph.imports import edges_of
from tests.conftest import FIXTURES_DIR, FakeGraphify


def raw(name: str) -> dict[str, Any]:
    text = (FIXTURES_DIR / "codegraph" / f"raw_{name}.json").read_text(encoding="utf-8")
    graph: dict[str, Any] = json.loads(text)
    return graph


def test_python() -> None:
    """``__init__`` has ``from pkg import b``, ``b`` has ``from . import a``; ``c`` imports ``d``
    for types only and ``e`` in a function; ``e`` and ``self_`` import themselves."""
    assert edges_of(raw("py")) == {
        ("pkg/__init__.py", "pkg/b.py"),
        ("pkg/a.py", "pkg/b.py"),
        ("pkg/b.py", "pkg/a.py"),
        ("pkg/d.py", "pkg/c.py"),
        ("pkg/e.py", "pkg/c.py"),
    }


def test_typescript() -> None:
    """An alias of ``tsconfig.json``, an ``index.ts``, a re-export and a ``.js`` ending; ``c``
    imports ``a`` for types only, and ``q`` imports ``r`` when it runs."""
    assert edges_of(raw("ts")) == {
        ("src/a.ts", "src/b.ts"),
        ("src/b.ts", "src/c.ts"),
        ("src/one.ts", "src/two.ts"),
        ("src/two.ts", "src/one.ts"),
        ("src/r.ts", "src/q.ts"),
        ("src/sub/index.ts", "src/sub/y.ts"),
        ("src/sub/y.ts", "src/sub/index.ts"),
    }


def test_a_symbol_of_the_package_makes_it_an_import_of_the_package() -> None:
    graph = raw("py")
    edge = {"source": "pkg_b", "target": "pkg_a_g", "relation": "imports"}
    graph["edges"].append({**edge, "context": "import", "source_location": "L1"})
    assert ("pkg/b.py", "pkg/__init__.py") in edges_of(graph)


@pytest.mark.parametrize(
    "graph", [{}, {"nodes": 1, "edges": [1]}, {"nodes": [{}], "edges": [{"relation": "imports"}]}]
)
def test_an_odd_graph_has_no_imports(graph: dict[str, Any]) -> None:
    assert edges_of(graph) == set()


def test_languages() -> None:
    assert in_languages(["a.py", "b.tsx", "c.rs", "d.go", "py"]) == {"a.py", "b.tsx"}


@pytest.fixture
def edges(home: Path, tmp_path: Path) -> Callable[[], set[tuple[str, str]]]:
    source, workspace = tmp_path / "source", tmp_path / "workspace"
    source.mkdir()
    workspace.mkdir()
    return lambda: import_edges(source, workspace, home)


@pytest.mark.integration
def test_a_graph_of_its_own_that_leaves_nothing(
    fake_graphify: FakeGraphify, edges: Callable[[], set[tuple[str, str]]], tmp_path: Path
) -> None:
    fake_graphify.configure(graph=raw("py"))
    assert len(edges()) == 5
    (call,) = fake_graphify.calls()
    assert call["argv"][-2:] == ["--force", "--no-cluster"]
    assert [path.name for path in cache_dir(tmp_path / "workspace").iterdir()] == ["lock"]


@pytest.mark.integration
def test_why_there_are_none(
    fake_graphify: FakeGraphify, edges: Callable[[], set[tuple[str, str]]], tmp_path: Path
) -> None:
    fake_graphify.configure(fail=["full"])
    with pytest.raises(NoCodeMap, match="full failed"):
        edges()
    folder = cache_dir(tmp_path / "workspace")
    with acquire_lock(folder / "lock"), pytest.raises(NoCodeMap, match="in use"):
        edges()


def test_no_program_here(edges: Callable[[], set[tuple[str, str]]]) -> None:
    with pytest.raises(NoCodeMap, match="no code map on this system"):
        edges()
