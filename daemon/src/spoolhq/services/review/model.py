"""The reviewer's inputs and result, as frozen values.

``ReviewInputs`` has no field for the implementer's transcript, summary or progress
note on purpose: the reviewer judges the code, not the implementer's claims about it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

from spoolhq.services.agents import Outcome
from spoolhq.services.context import PageMarkers, ProductNote, ProductView, UiView
from spoolhq.services.notes import ROOT, NotesHome

Verdict = Literal["approved", "changes_requested", "needs_human"]
"""Computed by ``verdict.compute_verdict``; ``needs_human`` only when the reviewer's
answer could not be read twice. Never taken from the reviewer's answer."""
ItemResult = Literal["met", "not_met", "not_checked"]
"""``not_checked``: the diff and the repository can't show it. Never a pass."""
ProblemKind = Literal["breaks", "duplicates", "contradicts"]
"""``breaks``: something else in the product stops working; ``duplicates``: it builds again
what exists; ``contradicts``: it goes against a recorded decision or the UI spec."""
ProblemWeight = Literal["main", "edge"]
"""``main``: someone meets it in normal use; ``edge``: only in unusual circumstances."""


class AssertionCheck(Protocol):
    """One thing a partly covered item claims, and the cases and other gates that proved
    it, if any."""

    @property
    def text(self) -> str: ...

    @property
    def cases(self) -> Sequence[str]: ...

    @property
    def gates(self) -> Sequence[str]: ...


class GateCheck(Protocol):
    """How the gates checked an item; ``services.gates.GateCheck`` is the one in use."""

    @property
    def passed(self) -> bool: ...

    @property
    def partial(self) -> bool:
        """The gate proved only part of the item, or nothing says how much: the reviewer
        judges it."""
        ...

    @property
    def assertions(self) -> Sequence[AssertionCheck]:
        """A partly covered item's assertions, when its case file gives them."""
        ...

    def describe(self) -> str:
        """The gate, its result and the cases that proved it, for the prompt and the item."""
        ...


@dataclass(frozen=True)
class GateLine:
    name: str
    command: str
    status: str
    """The gate's status: ``passed``, ``failed``, ``timed_out``, ``skipped`` or ``error``."""


@dataclass(frozen=True)
class BugProofView:
    """What a bug's tests did on the code without the fix; all of it is untrusted."""

    status: str
    reason: str
    tests: tuple[str, ...] = ()
    output: str = ""
    run_note: str | None = None
    """What the implementer said about its work, only when it changed no test: why none can show
    the bug may stand only there. A claim to check, like the ticket's."""


@dataclass(frozen=True)
class ReviewInputs:
    ticket_id: str
    title: str
    body: str
    done_when: tuple[str, ...]
    """The ``## Done when`` items, as written; item ``1`` is ``done_when[0]``."""
    gate_checked: Mapping[int, GateCheck]
    """Item index → how the gates checked it, only for items the gates checked; a
    ``partial`` one is still the reviewer's."""
    diff: str
    """``git diff <base>...HEAD`` of the committed work."""
    changed_files: tuple[str, ...]
    """Every path the diff touches, repo-relative; both names of a renamed file."""
    gate_summary: tuple[GateLine, ...]
    worktree: Path
    """Absolute; the reviewer's working directory, which it can read but not change."""
    notes_home: NotesHome = ROOT
    """Where SpoolHQ's notes are; the repo's own notes files are reviewed like any other."""
    coverage_report: str | None = None
    """The report this commit's test gate wrote, not in the change: evidence for an item
    that states a coverage figure, and for nothing else."""
    spec: str | None = None
    """The project's spec, whole: what an item that refers to it means, never evidence."""
    feature: str | None = None
    """The brief of the ticket's feature, likewise."""
    existing_setup: bool = False
    """The ticket only gives existing code its commands, so any other change is a fault."""
    spoolhq_files: tuple[str, ...] = ()
    """The changed lockfiles only SpoolHQ's lock step wrote: never a finding or a problem."""
    ui: UiView | None = None
    """The ticket's part of the UI spec, as the implementer got it."""
    markers: PageMarkers | None = None
    """The marks the ``ui_shell`` gate needs in the pages: never outside the scope. None when
    no page is ever checked."""
    page_notes: tuple[str, ...] = ()
    """What that gate noticed without failing; untrusted."""
    bug_proof: BugProofView | None = None
    """Only for a ticket that fixes a bug."""
    product: ProductView | None = None
    """The product around the ticket (T120), and what a product problem is checked against.
    ``None``: the prompt doesn't ask for any, and one reported all the same is dropped."""
    off_limits: tuple[str, ...] = ()
    """The files and folders the implementer can never change: no fix may ask for that."""
    test_paths: tuple[str, ...] = ()
    """The globs of the project's test files, which a diff that is too long shows last."""
    asked_before: tuple[ProductNote, ...] = ()
    """The product problems that sent earlier attempts back, newest first: what those reviews
    said, never the implementer's account. Their files are never a scope finding."""


@dataclass(frozen=True)
class Evidence:
    file: str
    """A path in the change, or the coverage report."""
    location: str
    """A line range or a symbol name, as the reviewer wrote it."""


@dataclass(frozen=True)
class ItemVerdict:
    index: int
    item: str
    """The "Done when" item's text."""
    result: ItemResult
    reason: str
    source: Literal["reviewer", "gates"]
    evidence: tuple[Evidence, ...] = ()
    downgraded: str | None = None
    """Why code made the reviewer's ``met`` or ``not_met`` a ``not_checked``."""
    said: ItemResult | None = None
    """What the reviewer said before that; None when its result stands."""


@dataclass(frozen=True)
class ScopeFinding:
    file: str
    """A changed file outside what the ticket's scope describes."""
    reason: str


@dataclass(frozen=True)
class ProductProblem:
    """A clash between the change and the rest of the product; code confirmed that both
    places are where they have to be, not that the reviewer is right about them."""

    kind: ProblemKind
    file: str
    """A changed file."""
    location: str
    against: Evidence
    """What it clashes with: a file that was there before the change."""
    problem: str
    fix: str
    covered_by: str | None = None
    """The open ticket the fix is left for."""
    weight: ProblemWeight = "main"
    when: str | None = None
    """What someone does to run into it, as the reviewer says; None when it didn't."""
    replaces_decision: int | None = None
    """The recorded decision the ticket itself asks to change (T126): marked as superseded at
    the merge, and nothing to fix."""
    repeats: int | None = None
    """The entry of ``asked_before``, counted from 1, that is still there (T129)."""

    @property
    def sent_back(self) -> bool:
        """The one rule for what has to be fixed before the ticket merges."""
        settled = self.covered_by is not None or self.replaces_decision is not None
        return self.weight == "main" and not settled

    @property
    def follow_up(self) -> bool:
        """Neither sent back nor left for another ticket: recorded, and the ticket merges."""
        return self.weight == "edge" and self.covered_by is None


@dataclass(frozen=True)
class ReviewResult:
    run_outcome: Outcome
    verdict: Verdict | None
    """``None`` when the run didn't complete; ``run_outcome`` says why."""
    items: tuple[ItemVerdict, ...]
    summary: str
    """SpoolHQ's own text when there is no usable review: the run's error, or why the
    answer could not be read. Empty otherwise."""
    attempts: int
    invalid_errors: tuple[str, ...]
    """Why an attempt's output was rejected, each prefixed ``attempt N: ``."""
    diff_trimmed: bool
    input_tokens: int
    output_tokens: int
    cost_micro_usd: int | None
    reset_at: datetime | None
    cache_read_tokens: int = 0
    rule: str = ""
    """Why code computed this ``verdict``."""
    scope_findings: tuple[ScopeFinding, ...] = ()
    ignored: tuple[str, ...] = ()
    """What code ignored in the reviewer's answer: a stated verdict, dropped findings."""
    product_problems: tuple[ProductProblem, ...] = ()
    """Those sent back, those left for another ticket (``covered_by``), the follow-ups and the
    decisions the ticket replaces."""
    errored: bool = False
    """The run ended with an error of the agent's own (``RunResult.errored``)."""

    def unmet(self) -> tuple[ItemVerdict, ...]:
        """The items that are not met or could not be checked."""
        return tuple(item for item in self.items if item.result != "met")

    def to_fix(self) -> tuple[ProductProblem, ...]:
        """The product problems sent back."""
        return tuple(p for p in self.product_problems if p.sent_back)
