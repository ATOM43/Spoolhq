"""The failing tests of an attempt, read back from its stored gate results: for the reason of a
no-progress stop, and for what changed since an earlier attempt (T127). The stored results have
their secrets redacted; the names are untrusted text."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from spoolhq.services.context import FailingChanges
from spoolhq.services.gates import same_test
from spoolhq.services.runloop.withdrawals import one_line
from spoolhq.services.runs import ArtifactName, Attempt, attempt_files

REASON_TESTS = 3
REASON_CHARS = 120
"""The most of one test's name in a block's reason."""
PROMPT_CHARS = 300
"""The most of one test's name in a prompt."""


def shown(name: str, limit: int = PROMPT_CHARS) -> str:
    """``name`` as it is when it is one short printable line, else made one."""
    return name if name.isprintable() and len(name) <= limit else one_line(name, limit)


def gate_results(workspace: Path, attempt: Attempt) -> list[dict[str, Any]]:
    """The attempt's stored gate results; none when its gates didn't run."""
    path = attempt_files(workspace, attempt).get(ArtifactName.GATES.value)
    if path is None:
        return []
    try:
        results = json.loads(path.read_text(encoding="utf-8")).get("results", [])
    except (OSError, ValueError, AttributeError):
        return []
    return results if isinstance(results, list) else []


def failing_names(results: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name for result in results for name in result["failing_tests"]))


def first_tests(workspace: Path, attempt: Attempt) -> str:
    """The attempt's first failing tests, ``a, b, c and 2 more``; empty when it names none."""
    names = failing_names(gate_results(workspace, attempt))
    more = len(names) - REASON_TESTS
    text = ", ".join(shown(name, REASON_CHARS) for name in names[:REASON_TESTS])
    return f"{text} and {more} more" if more > 0 else text


def _tells(results: Sequence[Mapping[str, Any]], other: Sequence[Mapping[str, Any]]) -> bool:
    """Whether ``results`` say how the tests that fail in ``other`` did: they name failing
    tests, or the gates that named those passed. A build that broke says neither."""
    status = {result["name"]: result["status"] for result in results}
    gates = [result["name"] for result in other if result["failing_tests"]]
    return bool(failing_names(results)) or all(status.get(gate) == "passed" for gate in gates)


def changed_tests(
    workspace: Path, gates: Mapping[str, Any], earlier: Sequence[Attempt]
) -> FailingChanges | None:
    """How the failing tests in ``gates`` differ from those of the newest of the ``earlier``
    attempts whose gates ran; None when they don't, or when that can't be said."""
    results = gates.get("results", [])
    for attempt in reversed(earlier):
        if before := gate_results(workspace, attempt):
            break
    else:
        return None
    if not (_tells(results, before) and _tells(before, results)):
        return None
    old = {same_test(name): shown(name) for name in failing_names(before)}
    new = {same_test(name): shown(name) for name in failing_names(results)}
    if old.keys() == new.keys():
        return None
    return FailingChanges(
        since=attempt.number,
        fixed=tuple(name for key, name in old.items() if key not in new),
        new=tuple(name for key, name in new.items() if key not in old),
        still=tuple(name for key, name in new.items() if key in old),
    )
