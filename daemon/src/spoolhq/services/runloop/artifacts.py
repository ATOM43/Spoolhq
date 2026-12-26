"""An attempt's ``gates.json``, ``review.json`` and ``diff.patch`` as typed reports for
the Run tab. The files stay as the run loop writes them (the retry prompt, the PR body
and the policy read them); these functions only reshape them. All text is untrusted."""

import ast
import re
from dataclasses import dataclass
from typing import Any, Literal, get_args

from spoolhq.services.gates import CoverageState, first_failure, split_lines
from spoolhq.services.review import (
    Evidence,
    ItemResult,
    ProblemKind,
    ProductProblem,
    ScopeFinding,
    Verdict,
)

GateState = Literal["passed", "failed", "timed_out", "skipped", "not_checked"]
FileStatus = Literal["added", "modified", "deleted", "renamed"]
PATCH_LINES = 2_000
"""A file's patch is cut after this many lines."""


@dataclass(frozen=True)
class GateReport:
    name: str
    command: str
    state: GateState
    duration_ms: int
    output: str
    """The trimmed output of a gate that didn't pass; empty for one that passed."""
    first_failure_line: int | None
    """Index of the first failure line in ``output``'s lines."""
    truncated: bool


@dataclass(frozen=True)
class CoverageReport:
    """The test guard's coverage check (T73), as ``Coverage.record`` stored it."""

    state: CoverageState
    measured: float | None
    mark: float | None
    """The high-water mark; null until a ticket merged with a coverage total."""
    tolerance: float
    floor: float
    lowest: float
    """The lowest total that passes."""
    text: str
    """The check in one line: the result and its numbers, or why there was none."""
    merges: int | None = None
    """How many merges the mark is the best of; null from when it was the best of all."""


@dataclass(frozen=True)
class GatesReport:
    passed: bool
    results: list[GateReport]
    stopped: str | None
    """The implementer stopped early (``max_turns``, …) and no gate ran."""
    coverage: CoverageReport | None = None
    """Null when no gate ran, or the attempt is from before T73."""


@dataclass(frozen=True)
class ReviewItem:
    text: str
    result: ItemResult
    reason: str
    evidence: list[Evidence]
    """Where the change shows it; empty for an item the gates checked."""
    downgraded: str | None
    """Why code made the reviewer's answer ``not_checked``; null when it stands."""


@dataclass(frozen=True)
class ReviewReport:
    verdict: Verdict | None
    """Computed by SpoolHQ, not the reviewer. None when the reviewer didn't finish;
    ``stopped`` says why."""
    rule: str
    """Why the verdict is what it is; empty for a review from before T72."""
    items: list[ReviewItem]
    """In the ticket's "Done when" order."""
    scope_findings: list[ScopeFinding]
    """Changed files outside the ticket's scope."""
    ignored: list[str]
    """What SpoolHQ ignored in the reviewer's answer, one line each."""
    summary: str
    stopped: str | None
    product_problems: list[ProductProblem] | None = None
    """Clashes with the rest of the product: left for another ticket (``covered_by``), else
    sent back (``weight`` ``main``) or a follow-up (``edge``). Null for a review from before
    T120."""


@dataclass(frozen=True)
class DiffFile:
    path: str
    old_path: str | None
    """The path before a rename."""
    status: FileStatus
    additions: int
    deletions: int
    binary: bool
    patch: str
    """The hunks, from the first ``@@`` line; empty for a binary or mode-only change."""
    truncated: bool


@dataclass(frozen=True)
class DiffReport:
    files: list[DiffFile]
    truncated: bool
    """Some file's patch was cut at ``PATCH_LINES``."""


def _state(status: str) -> GateState:
    if status in ("passed", "timed_out", "skipped", "not_checked"):
        return status  # type: ignore[return-value]
    return "failed"  # failed, and error: the program couldn't start


def gates_report(data: dict[str, Any]) -> GatesReport:
    """The report of a stored ``gates.json``."""
    if "stopped" in data:
        return GatesReport(passed=False, results=[], stopped=str(data["stopped"]))
    results = []
    for item in data.get("results", []):
        output = str(item.get("excerpt") or "")
        state = _state(str(item.get("status")))
        failure = first_failure(split_lines(output)) if state in ("failed", "timed_out") else None
        results.append(
            GateReport(
                name=str(item.get("name")),
                command=str(item.get("command") or ""),
                state=state,
                duration_ms=round(float(item.get("duration_s") or 0) * 1000),
                output=output,
                first_failure_line=failure,
                truncated=bool(item.get("output_truncated") or item.get("excerpt_trimmed")),
            )
        )
    check = data.get("coverage_check")
    return GatesReport(
        passed=bool(data.get("passed")),
        results=results,
        stopped=None,
        coverage=CoverageReport(**check) if check else None,
    )


def item_result(item: dict[str, Any]) -> ItemResult:
    """A stored review item's result; reviews from before T72 have only ``met``. Anything
    unknown is ``not_checked``, never a pass."""
    if "result" not in item:
        return "met" if item.get("met") else "not_met"
    result = item["result"]
    return result if result in ("met", "not_met") else "not_checked"


def stored_problems(data: dict[str, Any]) -> list[ProductProblem] | None:
    """The product problems of a stored ``review.json``; None for one from before T120. One
    without a known weight counts as ``main``, so it is never let through."""
    if data.get("product_problems") is None:
        return None
    return [
        ProductProblem(
            kind=p["kind"],
            file=str(p["file"]),
            location=str(p["location"]),
            against=Evidence(str(p["against"]["file"]), str(p["against"]["location"])),
            problem=str(p["problem"]),
            fix=str(p["fix"]),
            covered_by=str(p["covered_by"]) if p.get("covered_by") else None,
            weight="edge" if p.get("weight") == "edge" else "main",
            when=str(p["when"]) if p.get("when") else None,
            replaces_decision=int(p["replaces_decision"]) if p.get("replaces_decision") else None,
        )
        for p in data["product_problems"]
        if p["kind"] in get_args(ProblemKind)
    ]


def review_report(data: dict[str, Any]) -> ReviewReport:
    """The report of a stored ``review.json``."""
    if "stopped" in data:
        return ReviewReport(
            verdict=None,
            rule="",
            items=[],
            scope_findings=[],
            ignored=[],
            summary="",
            stopped=str(data["stopped"]),
        )
    items = sorted(data.get("items", []), key=lambda item: int(item.get("index", 0)))
    verdict = data.get("verdict")
    if verdict == "approve":  # before T72
        verdict = "approved"
    return ReviewReport(
        verdict=verdict if verdict in ("approved", "changes_requested", "needs_human") else None,
        rule=str(data.get("rule") or ""),
        items=[
            ReviewItem(
                text=str(i.get("item")),
                result=item_result(i),
                reason=str(i.get("reason") or ""),
                evidence=[
                    Evidence(str(e["file"]), str(e["location"])) for e in i.get("evidence") or []
                ],
                downgraded=str(i["downgraded"]) if i.get("downgraded") else None,
            )
            for i in items
        ],
        scope_findings=[
            ScopeFinding(str(f["file"]), str(f["reason"])) for f in data.get("scope_findings") or []
        ],
        ignored=[str(line) for line in data.get("ignored") or []],
        summary=str(data.get("summary") or ""),
        stopped=None if verdict else str(data.get("run_outcome") or "error"),
        product_problems=stored_problems(data),
    )


_QUOTED = r'"(?:[^"\\]|\\.)*"'
_HEADER_QUOTED = re.compile(f"({_QUOTED}) ({_QUOTED})")


def _unquote(name: str) -> str:
    """A path as git prints it: C-quoted (octal UTF-8 bytes) when it has odd characters,
    and with a tab after it when it has spaces."""
    name = name.removesuffix("\t")
    if len(name) >= 2 and name[0] == name[-1] == '"':
        try:
            value = ast.literal_eval("b" + name)
        except (ValueError, SyntaxError):
            return name[1:-1]
        return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else name
    return name


def _strip(path: str, prefix: str) -> str:
    path = _unquote(path)
    return path.removeprefix(prefix)


def _header_path(header: str) -> str:
    """The path in ``diff --git a/P b/P`` (both sides are the same unless renamed)."""
    quoted = _HEADER_QUOTED.fullmatch(header)
    if quoted:
        return _strip(quoted[2], "b/")
    half = (len(header) - 5) // 2  # "a/" + P + " b/" + P
    return header[2 : 2 + half] if half > 0 else header


def _file(chunk: str) -> DiffFile:
    lines = chunk.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    status: FileStatus = "modified"
    old = new = renamed_from = renamed_to = None
    binary = False
    start = len(lines)
    for index, line in enumerate(lines[1:], start=1):
        if line.startswith("@@"):
            start = index
            break
        if line.startswith("new file mode"):
            status = "added"
        elif line.startswith("deleted file mode"):
            status = "deleted"
        elif line.startswith("rename from "):
            renamed_from = _unquote(line.removeprefix("rename from "))
        elif line.startswith("rename to "):
            renamed_to = _unquote(line.removeprefix("rename to "))
        elif line.startswith("--- ") and line != "--- /dev/null":
            old = _strip(line[4:], "a/")
        elif line.startswith("+++ ") and line != "+++ /dev/null":
            new = _strip(line[4:], "b/")
        elif line.startswith(("Binary files ", "GIT binary patch")):
            binary = True
    if renamed_from is not None:
        status = "renamed"
    path = new or renamed_to or old or _header_path(lines[0])
    hunks = [] if binary else lines[start:]
    return DiffFile(
        path=path,
        old_path=renamed_from,
        status=status,
        additions=sum(1 for line in hunks if line.startswith("+")),
        deletions=sum(1 for line in hunks if line.startswith("-")),
        binary=binary,
        patch="\n".join(hunks[:PATCH_LINES]),
        truncated=len(hunks) > PATCH_LINES,
    )


def diff_report(text: str) -> DiffReport:
    """The files of a stored ``git diff`` (``diff.patch``), in diff order. Content lines
    start with a space, ``+``, ``-`` or ``\\``, so a line starting ``diff --git `` is
    always a file header; ``\\r`` at line ends is kept."""
    chunks = re.split(r"^diff --git ", text, flags=re.MULTILINE)[1:]
    files = [_file(chunk) for chunk in chunks]
    return DiffReport(files=files, truncated=any(f.truncated for f in files))
