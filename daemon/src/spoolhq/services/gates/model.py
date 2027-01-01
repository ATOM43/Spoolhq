"""Gate results: one per configured command, and the run of all three."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal, TypedDict

from spoolhq.services.gates.ui_report import UiReport

GateName = Literal[
    "install",
    "lint",
    "test",
    "smoke",
    "ui_shell",
    "acceptance",
    "format",
    "file_size",
    "test_guard",
    "secret_scan",
    "bug_proof",
]
"""The command gates, plus the built-in ones: the app shell (``ui_shell.py``), file size
(``size.py``), the test guard (``test_guard.py``) the secret scan (``secrets.py``)
and, for a bug's ticket, the bug proof (``runloop/bug_proof.py``).
``format`` is the format gate, which runs ``commands.format_check`` (or
``commands.format`` and asks git) right before ``lint``."""
GATE_NAMES: tuple[GateName, ...] = ("install", "lint", "test")
"""The stack commands every project sets, in the order they run."""
FORMAT: GateName = "format"
"""The optional gate that checks formatting, between ``install`` and ``lint``."""
SMOKE: GateName = "smoke"
"""The optional gate that runs the project's own smoke command, right after ``test``."""
UI_SHELL: GateName = "ui_shell"
"""Judges what the smoke command reported about the UI's pages, right after it."""
ACCEPTANCE: GateName = "acceptance"
"""The ticket's own acceptance cases (``acceptance.py``), right after ``ui_shell``."""
BUG_PROOF: GateName = "bug_proof"
"""A bug's ticket: its tests, run on the code without the fix, as the last gate."""


class GateStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    SKIPPED = "skipped"
    ERROR = "error"
    """The program wasn't found or couldn't start."""
    NOT_CHECKED = "not_checked"
    """Nothing to check (no smoke command, no acceptance cases): never a pass."""


GATE_OK = (GateStatus.PASSED, GateStatus.SKIPPED, GateStatus.NOT_CHECKED)
"""The statuses that don't fail the run. A skipped gate is one whose command isn't set,
or is turned off (or install failed, which fails the run)."""


class GateFailureData(TypedDict):
    """The fields of T10's ``GateFailure``, so the run loop can build one from it."""

    command: str
    exit_code: int | None
    timed_out: bool
    output_excerpt: str


@dataclass(frozen=True)
class FileChange:
    """One file a ticket adds, changes, renames or deletes, read by the caller from git."""

    path: str
    """The path after the ticket (the old one for a deleted file)."""
    before: bytes | None
    """The content before the ticket; ``None`` for a new file."""
    deleted: bool = False
    old_path: str | None = None
    """The path before a rename."""
    added: tuple[tuple[int, str], ...] = ()
    """The added lines, as (line number in the new file, text)."""


@dataclass(frozen=True)
class GateResult:
    name: GateName
    command: str
    status: GateStatus
    exit_code: int | None
    """``None`` when the command timed out, was skipped or couldn't start."""
    duration_s: float
    excerpt: str
    """The trimmed output of a gate that didn't pass (the error for ``error``)."""
    failing_tests: tuple[str, ...]
    output_lines: int
    output_truncated: bool
    log_path: Path | None
    """The full output; ``None`` when the command never ran."""
    excerpt_trimmed: bool = False
    """``excerpt`` is shorter than the output (``build_excerpt`` cut lines from it)."""
    detail: str = ""
    """A hash of what exactly failed (``detail.py``), from the full output; empty when it
    passed or no command ran."""
    notes: tuple[str, ...] = ()
    """What ``ui_shell`` noticed without failing; also in ``excerpt``. Untrusted."""


@dataclass(frozen=True)
class BugProof:
    """What a bug's tests did on the code without the fix; kept in ``gates.json``."""

    status: GateStatus
    reason: str
    put: tuple[str, ...] = ()
    """The branch's test files that were put on the old code."""
    tests: tuple[str, ...] = ()
    """The tests that failed there. Not in ``GateResult.failing_tests``, which are to be fixed."""
    output: str = ""
    """The trimmed output, for the reviewer. Untrusted."""
    log: str = ""
    """The full output, relative to the workspace."""
    duration_s: float = 0.0
    key: tuple[str, ...] = ()
    """The old commit, the hash of the files and the two commands: with the same ones the
    result is used again. Empty for one that says nothing about them."""
    taken_from: int | None = None
    """The earlier attempt it is the result of."""


@dataclass(frozen=True)
class GateRun:
    results: tuple[GateResult, ...]
    ui_report: UiReport | None = None
    """What a passed smoke command said about the pages; None when it wasn't asked."""
    bug_proof: BugProof | None = None
    """Only for a bug's ticket; its row is among ``results``."""

    @property
    def passed(self) -> bool:
        return all(result.status in GATE_OK for result in self.results)

    @property
    def first_failure(self) -> GateResult | None:
        return next(
            (result for result in self.results if result.status not in GATE_OK),
            None,
        )

    @property
    def failed_commands(self) -> str:
        """Every gate that didn't pass, in run order: ``"just lint, test guard"``."""
        return ", ".join(r.command for r in self.results if r.status not in GATE_OK)

    def to_gate_failures(self) -> tuple[GateFailureData, ...]:
        """The failed and timed-out gates, shaped like T10's ``GateFailure``."""
        return tuple(
            GateFailureData(
                command=result.command,
                exit_code=result.exit_code,
                timed_out=result.status is GateStatus.TIMED_OUT,
                output_excerpt=result.excerpt,
            )
            for result in self.results
            if result.status in (GateStatus.FAILED, GateStatus.TIMED_OUT)
        )


@dataclass(frozen=True)
class DoneWhenCheck:
    item: str
    """The "Done when" line."""
    command: str
    """The backticked command in it."""
    status: Literal["passed", "failed", "not_a_gate"]


@dataclass(frozen=True)
class AssertionCheck:
    """One thing an item claims, and the cases and other gates that proved it; none: the
    reviewer's."""

    text: str
    cases: tuple[str, ...] = ()
    gates: tuple[str, ...] = ()


@dataclass(frozen=True)
class GateCheck:
    """How the gates checked one "Done when" item: whether it passed, which gate (or the
    command a command item names), and the acceptance cases that proved it."""

    passed: bool
    gate: str
    cases: tuple[str, ...] = ()
    partial: bool = False
    """The cases and gates don't cover every assertion, so the item is the reviewer's to judge and
    ``passed`` is only what the gate said."""
    assertions: tuple[AssertionCheck, ...] = ()
    """A partly covered item's assertions; empty when its case file has none (pre-T100)."""
    also: tuple[str, ...] = ()
    """The other gates that passed and are the item's, named as ``gate`` is."""

    def describe(self) -> str:
        """``acceptance passed, case "Smoke check…"``, and how much of a partly covered item
        that proves."""
        said = f"{self.gate} {'passed' if self.passed else 'failed'}"
        if self.cases:
            names = ", ".join(f'"{" ".join(name.split())}"' for name in self.cases)
            said = f"{said}, case{'s' if len(self.cases) > 1 else ''} {names}"
        said += "".join(f"; {gate} passed" for gate in self.also)
        if not self.partial:
            return said
        if not self.assertions:
            return f"{said}; the case file doesn't say how much of the item that proves"
        proved = sum(bool(a.cases or a.gates) for a in self.assertions)
        return f"{said}, proving {proved} of {len(self.assertions)} assertions"
