"""Files that import each other, from the import edges of the project's Graphify graph."""

from collections import deque
from collections.abc import Collection, Iterable

from spoolhq.services.audit.files import is_own
from spoolhq.services.audit.look import Look, Measured, NotMeasured
from spoolhq.services.audit.look import Stopped as Cancelled
from spoolhq.services.audit.model import finding
from spoolhq.services.codegraph import NoCodeMap, Stopped, import_edges, in_languages

MAX_STARTS = 1_000
"""shortcut: in a larger group the shortest cycle is looked for only from this many files, until
a repository shows that it matters."""
Graph = dict[str, list[str]]


def _reach(graph: Graph, start: str, done: set[str]) -> list[str]:
    """What can be reached from ``start`` and isn't in ``done``, each after what it leads to."""
    order: list[str] = []
    stack = [(start, iter(graph[start]))]
    done.add(start)
    while stack:
        node, rest = stack[-1]
        for other in rest:
            if other not in done:
                done.add(other)
                stack.append((other, iter(graph[other])))
                break
        else:
            order.append(node)
            stack.pop()
    return order


def groups(edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    """The groups of files that all reach each other (Kosaraju), each sorted; no file alone."""
    graph: Graph = {}
    back: Graph = {}
    for source, target in sorted(edges):
        for one, a, b in ((graph, source, target), (back, target, source)):
            one.setdefault(a, []).append(b)
            one.setdefault(b, [])
    done: set[str] = set()
    order = [node for start in graph if start not in done for node in _reach(graph, start, done)]
    done = set()
    found = [_reach(back, start, done) for start in reversed(order) if start not in done]
    return sorted(sorted(group) for group in found if len(group) > 1)


def shortest(edges: Iterable[tuple[str, str]], group: Collection[str]) -> list[str]:
    """The shortest cycle in ``group``, from its first file by name; of equal ones the first."""
    inside = set(group)
    graph: Graph = {node: [] for node in sorted(inside)}
    for source, target in sorted(edges):
        if source in inside and target in inside:
            graph[source].append(target)
    best: list[str] = []
    for start in list(graph)[:MAX_STARTS]:
        came: dict[str, str] = {}
        queue = deque([(start, 1)])
        while queue and (not best or queue[0][1] < len(best)):
            node, length = queue.popleft()
            if start in graph[node]:
                best = [node]
                while best[0] != start:
                    best.insert(0, came[best[0]])
                break
            for other in graph[node]:
                if other not in came:
                    came[other] = node
                    queue.append((other, length + 1))
        if len(best) == 2:
            break
    return best


def measure_cycles(look: Look) -> Measured:
    if not look.settings.context.code_map_chars:
        raise NotMeasured("the code map is off (context.code_map_chars is 0)")
    own = in_languages(file.path for file in look.files if is_own(file.path))
    if not own:
        raise NotMeasured("there is no Python, JavaScript or TypeScript file")
    try:
        found = import_edges(look.worktree, look.run_data, look.home, stopped=look.cancel.is_set)
    except Stopped:
        raise Cancelled from None
    except NoCodeMap as exc:
        raise NotMeasured(str(exc)) from exc
    edges = {(a, b) for a, b in found if a in own and b in own}
    look.edges = edges
    findings = []
    for group in groups(edges):
        look.check_cancel()
        cycle = shortest(edges, group)
        text = f"{len(group)} files import each other, the shortest way over {len(cycle)} files"
        findings.append(
            finding("cycle", group[0], "cycle", text, number=len(group), files=group, cycle=cycle)
        )
    return Measured(findings, {"imports": len(edges), "groups": len(findings)})
