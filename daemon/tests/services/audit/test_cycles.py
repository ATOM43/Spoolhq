"""Groups of files that import each other, and the shortest cycle in each."""

from typing import Any

import pytest

from spoolhq.services.audit.cycles import groups, shortest
from tests.conftest import FakeGraphify
from tests.services.audit.conftest import World, found


def ring(*names: str) -> set[tuple[str, str]]:
    return set(zip(names, (*names[1:], names[0]), strict=True))


@pytest.mark.parametrize(
    ("edges", "expected"),
    [
        (ring("a", "b"), [(["a", "b"], ["a", "b"])]),
        (ring("b", "d", "a", "e", "c"), [(["a", "b", "c", "d", "e"], ["a", "e", "c", "b", "d"])]),
        (ring("a", "b") | ring("b", "c", "d"), [(["a", "b", "c", "d"], ["a", "b"])]),
        (ring("a", "b") | ring("c", "d") | {("b", "c")}, [(["a", "b"],) * 2, (["c", "d"],) * 2]),
        (ring("a", "b", "c", "d") | {("c", "a")}, [(["a", "b", "c", "d"], ["a", "b", "c"])]),
        ({("a", "a"), ("a", "b")}, []),
        ({("a", "b"), ("b", "c"), ("a", "c")}, []),
        (set(), []),
    ],
    ids=["two", "five", "a shared file", "two groups", "a shortcut", "itself", "no cycle", "none"],
)
def test_groups_and_their_shortest_cycle(edges: set[tuple[str, str]], expected: Any) -> None:
    found = groups(edges)
    assert [(group, shortest(edges, group)) for group in found] == expected


def test_a_long_ring_needs_no_deep_stack() -> None:
    names = [f"{n:05}" for n in range(3_000)]
    (group,) = groups(ring(*names))
    assert len(group) == 3_000


def graph(*edges: tuple[str, str]) -> dict[str, Any]:
    names = {name for edge in edges for name in edge}
    return {
        "nodes": [
            {"id": n, "label": n.rpartition("/")[2], "source_file": n, "source_location": "L1"}
            for n in names
        ],
        "edges": [
            {"source": a, "target": b, "relation": "imports", "source_location": "L1"}
            for a, b in edges
        ],
    }


@pytest.mark.integration
def test_the_part(world: World, fake_graphify: FakeGraphify) -> None:
    files = ("src/a.py", "src/b.py", "node_modules/x.js", "node_modules/y.js")
    world.commit(dict.fromkeys(files, "x = 1\n"))
    edges = (*ring(*files[:2]), *ring(*files[2:]), ("src/a.py", "not/here.py"))
    fake_graphify.configure(graph=graph(*edges))
    report = world.audit()
    assert report.part("cycles").numbers == {"imports": 2, "groups": 1}
    (cycle,) = found(report, "cycle")
    assert (cycle.file, cycle.number) == ("src/a.py", 2)
    assert cycle.files == cycle.cycle == ("src/a.py", "src/b.py")


def test_why_it_was_not_measured(world: World) -> None:
    def reason() -> str | None:
        part = world.audit().part("cycles")
        assert part.state == "not_measured"
        return part.reason

    assert reason() == "there is no Python, JavaScript or TypeScript file"
    world.commit({"a.py": "a = 1\n"})
    assert reason() == "no code map on this system yet"
    world.settings(lambda project: setattr(project.context, "code_map_chars", 0))
    assert reason() == "the code map is off (context.code_map_chars is 0)"
