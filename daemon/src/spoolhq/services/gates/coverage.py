"""The coverage total: read from the report the test command writes, and the rule it must
meet.

A report is Cobertura XML (``<coverage line-rate="0.912">``) or a JSON summary
(coverage.py's ``totals.percent_covered`` or Istanbul's ``total.lines.pct``). The XML
is read with a regex on its root tag, never a parser, since the agent wrote the code
that wrote it. The high-water mark lives in the run history (``services/runs``); see
``docs/gates.md#coverage``.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

STORE_FILE = "coverage.json"
"""Main's total as SpoolHQ kept it before T73; only read, to seed the high-water mark."""
DEFAULT_TOLERANCE = 1.0
"""How many points below the high-water mark a ticket's total may be."""
CoverageState = Literal["passed", "failed", "not_checked"]
_COBERTURA = re.compile(r"<coverage\b[^>]*?\bline-rate=\"([0-9.]+)\"")


def _number(data: Any, *keys: str) -> float | None:
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return float(data) if isinstance(data, int | float) and not isinstance(data, bool) else None


def read_total(worktree: Path, report: str) -> float | None:
    """The total percentage in ``report`` (relative to ``worktree``), or ``None`` when it
    is missing, outside the worktree or unreadable."""
    path = worktree / report
    try:
        if not path.resolve().is_relative_to(worktree.resolve()) or not path.is_file():
            return None
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    total: float | None
    if text.lstrip().startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            return None
        total = _number(data, "totals", "percent_covered")
        if total is None:
            total = _number(data, "total", "lines", "pct")
    else:
        match = _COBERTURA.search(text[:10_000])
        total = float(match.group(1)) * 100 if match else None
    return round(total, 2) if total is not None and 0 <= total <= 100 else None


def stored_total(workspace: Path) -> float | None:
    """Main's total from before T73, or ``None``."""
    try:
        data = json.loads((workspace / STORE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _number(data, "total")


@dataclass(frozen=True)
class Coverage:
    """The ticket's total held against the project's high-water mark and floor (T73)."""

    total: float | None = None
    mark: float | None = None
    """The best total of the recent merges; None until one merged with a total."""
    tolerance: float = DEFAULT_TOLERANCE
    floor: float = 0.0
    merges: int = 1
    """How many merges the mark is the best of."""
    note: str = ""
    """Why nothing was measured."""
    problem: str = ""
    """What fails the check without a total (a missing report once there is a mark)."""

    @property
    def lowest(self) -> float:
        """The lowest total that passes. The floor holds whatever the tolerance allows."""
        if self.mark is None:
            return self.floor
        return max(self.floor, round(self.mark - self.tolerance, 6))

    @property
    def state(self) -> CoverageState:
        if self.problem:
            return "failed"
        if self.total is None:
            return "not_checked"
        return "failed" if self.total < self.lowest else "passed"

    @property
    def text(self) -> str:
        """The guard's line; it starts with ``Coverage``, which ``runloop/failures.py``
        relies on to tell a coverage failure from the guard's others."""
        if self.problem or self.total is None:
            return self.problem or self.note
        window = f"best of the last {self.merges} merges" if self.merges > 1 else "the last merge"
        mark = "none yet" if self.mark is None else f"{self.mark:g}% ({window})"
        numbers = (
            f"measured {self.total:g}%, high-water mark {mark}, "
            f"tolerance {self.tolerance} points, floor {self.floor:g}%"
        )
        if self.state == "passed":
            spare = round(self.total - self.lowest, 2)
            return f"Coverage passed, {spare} points to spare: {numbers}"
        # The floor is named alone: no tolerance or mark could let this total pass.
        why = (
            "below the floor"
            if self.total < self.floor
            else "more than the tolerance below the high-water mark"
        )
        return f"Coverage is {why}: {numbers}; the lowest that passes is {self.lowest:g}%"

    def record(self) -> dict[str, Any]:
        """``coverage_check`` in ``gates.json``, as the Gates panel and ``spool`` show it."""
        return {
            "state": self.state,
            "measured": self.total,
            "mark": self.mark,
            "merges": self.merges,
            "tolerance": self.tolerance,
            "floor": self.floor,
            "lowest": self.lowest,
            "text": self.text,
        }
