"""The inputs of a prompt, as plain frozen values.

Callers build these from the ticket store and the project settings; this package
imports no other service package but ``services.notes``.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from spoolhq.services.notes import ROOT, NotesHome

DEFAULT_MAX_CHARS = 120_000
DEFAULT_PROGRESS_ENTRIES = 3
DEFAULT_DECISIONS_LINES = 20
DEFAULT_CODE_MAP_CHARS = 8_000
DEFAULT_DECISION_AREAS = ("general", "api", "data", "ui", "infra", "testing")
ATTEMPT_KINDS: tuple[str, ...] = ("gate_retry", "review_retry", "conflict_retry", "pr_changes")


@dataclass(frozen=True)
class DependencyView:
    id: str
    title: str
    status: str


@dataclass(frozen=True)
class TicketView:
    id: str
    title: str
    body: str
    """The ticket file's markdown body exactly as stored."""
    depends_on: tuple[DependencyView, ...] = ()
    review_required: bool = False
    inputs: tuple[str, ...] = ()
    """Files and folders it reads and no ticket creates (untrusted paths)."""
    note: str | None = None
    """What a person said about it before its first attempt."""


@dataclass(frozen=True)
class UiView:
    """What one ticket gets of the approved UI spec; untrusted."""

    shared: str
    screens: tuple[tuple[str, str], ...] = ()
    """The repo-relative file and the text of each of the ticket's screens."""
    others: tuple[DependencyView, ...] = ()
    """The other open tickets that name one of the same screens."""
    files: frozenset[str] = frozenset()
    """Every file of the spec, also of the other screens."""


@dataclass(frozen=True)
class PageMarkers:
    """The marks the ``ui_shell`` gate looks for (T109), for one ticket. The ids come from the UI
    spec, which allows only lower-case letters, digits and hyphens there."""

    screens: tuple[str, ...] = ()
    """The ids of the ticket's screens."""
    with_parameter: tuple[str, ...] = ()
    """Those whose route has a ``:parameter``."""
    builds_shell: bool = False


@dataclass(frozen=True)
class RepoDocs:
    """The repository's notes; ``None`` means the file does not exist."""

    claude_md: str | None = None
    progress_md: str | None = None
    decisions_md: str | None = None
    decisions_selected: bool = False
    """``decisions_md`` already holds only the newest decisions (an expanded index)."""
    notes: tuple[str, ...] = ()
    """``<file>: [skipped: …]`` or ``<file>: [trimmed: …]`` for a note file left out
    because it is a symlink, or cut at ``MAX_READ_BYTES``; shown at the end of its block."""
    home: NotesHome = ROOT
    """Where ``progress_md`` and ``decisions_md`` come from."""
    repo_decisions_md: str | None = None
    """With SpoolHQ's notes in their own folder: the repo's own ``DECISIONS.md``."""
    repo_progress: bool = False
    """The same for the repo's own ``PROGRESS.md``, which the prompt only names."""


@dataclass(frozen=True)
class GateFailure:
    command: str
    """The command as configured, e.g. ``just test``."""
    exit_code: int | None
    """``None`` when the command timed out, and for the built-in gates."""
    timed_out: bool
    output_excerpt: str
    summary: str = ""
    """One line standing in for ``output_excerpt`` when the prompt has no room for it."""


@dataclass(frozen=True)
class FailedCommand:
    """A command the agent ran that failed (T98); never called a denial."""

    command: str
    exit_code: int | None
    """None when the backend reports no exit code in a field (Claude Code)."""
    output: str
    """The end of its output, cut to ``runloop.commands.OUTPUT_MAX``, the cut marked."""


@dataclass(frozen=True)
class InterruptedCommand:
    """A command the agent ran that a signal ended before it finished (exit above 128,
    T75): it has no result, so the prompt never presents one."""

    command: str
    exit_code: int
    duration_s: float | None
    """On SpoolHQ's clock; None when the backend sent no start event."""


@dataclass(frozen=True)
class ReviewNote:
    item: str
    """The "Done when" line."""
    met: bool
    reason: str
    label: str = ""
    """What to show instead of ``met`` or ``not met``: ``not checked``, ``out of scope``."""


@dataclass(frozen=True)
class ProductNote:
    """A problem a review found with the rest of the product (T120), for the agent that has
    to fix it; every text is untrusted."""

    kind: str
    """``breaks``, ``duplicates`` or ``contradicts``."""
    file: str
    location: str
    against_file: str
    against_location: str
    problem: str
    fix: str
    ticket_id: str = ""
    """The ticket whose review left it, when it was handed on to this one."""
    attempt: str = field(default="", compare=False)
    """The number of the attempt whose review asked for it, when that was an earlier one. Not
    compared: the same problem reported again is the same problem."""
    when: str = field(default="", compare=False)
    """What someone does to run into it; empty when the review didn't say. Not compared."""


@dataclass(frozen=True)
class FailingChanges:
    """How the failing tests of the last attempt differ from those of an earlier one (T127);
    the names are untrusted."""

    since: int
    """The number of the earlier attempt."""
    fixed: tuple[str, ...] = ()
    new: tuple[str, ...] = ()
    still: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreviousAttempt:
    kind: str
    """One of ``ATTEMPT_KINDS`` (T07's attempt kinds, as plain strings)."""
    number: int
    failing_tests: tuple[str, ...] = ()
    failing_changes: FailingChanges | None = None
    gate_failures: tuple[GateFailure, ...] = ()
    review_notes: tuple[ReviewNote, ...] = ()
    product_problems: tuple[ProductNote, ...] = ()
    """What the review found wrong with the rest of the product and sent back."""
    conflict_files: tuple[str, ...] = ()
    user_note: str | None = None
    """What the user wrote for this retry ("Note from the user")."""
    pr_review: str | None = None
    """The review that requested changes on the pull request (its body and inline
    comments), from GitHub: untrusted, shown in its own fenced block."""
    system_note: str | None = None
    """SpoolHQ's own explanation: a timeout, a turn limit, a conflict ("Note from SpoolHQ")."""
    attempt: int | None = None
    """The number of the attempt this prompt is for (T71)."""
    budget: int | None = None
    """The most attempts the round takes: 1 + gate_retries + review_retries."""
    failure_class: str | None = None
    """The last attempt's failure class (``runloop/failures.py``), a closed list."""
    format_command: str | None = None
    """``commands.format``, named when the class is ``format``."""
    lint_command: str | None = None
    """``commands.lint``, named for a ``format`` failure when no format command is set."""
    denied: tuple[str, ...] = ()
    """Commands a backend reported refusing in a structured field (T98): untrusted agent
    text. A command that asks to leave the sandbox, for one."""
    failed_commands: tuple[FailedCommand, ...] = ()
    interrupted_commands: tuple[InterruptedCommand, ...] = ()
    """Commands the last attempt's agent ran that failed (T98): untrusted output."""

    def __post_init__(self) -> None:
        if self.kind not in ATTEMPT_KINDS:
            expected = ", ".join(ATTEMPT_KINDS)
            raise ValueError(f"unknown attempt kind {self.kind!r}; expected one of: {expected}")
        if self.number < 1:
            raise ValueError(f"attempt number must be at least 1, got {self.number}")


@dataclass(frozen=True)
class SetupView:
    """What the ticket that sets the project up needs to know."""

    dependencies: tuple[str, ...]
    """The approved ones, a line per language."""
    not_installed: str | None
    """None when the packages are installed; else install's output (untrusted), empty when
    it didn't run yet."""
    existing: bool = False
    """The code was there before; the rest is only for that."""
    justfile: str | None = None
    recipes: tuple[str, ...] = ()
    """The commands that are recipes of the justfile."""
    own: tuple[tuple[str, str], ...] = ()
    """Name and text of the user's own commands, which stay."""


@dataclass(frozen=True)
class ContextInputs:
    ticket: TicketView
    spec: str | None
    """The workspace's ``CONTEXT.md``; ``None`` if it does not exist."""
    repo_docs: RepoDocs
    feature: str | None = None
    """The brief of the ticket's feature (untrusted); ``None`` without one."""
    commands: Mapping[str, str] = field(default_factory=dict)
    """The project's stack commands, by name, in the order to list them."""
    previous: PreviousAttempt | None = None
    max_chars: int = DEFAULT_MAX_CHARS
    progress_entries: int = DEFAULT_PROGRESS_ENTRIES
    """The newest ``PROGRESS.md`` entries to include, before the character budget."""
    decisions_lines: int = DEFAULT_DECISIONS_LINES
    """The newest non-blank ``DECISIONS.md`` lines to include, before the budget."""
    code_map: str | None = None
    """The code graph report's summary (``services/codegraph``); untrusted."""
    code_map_chars: int = DEFAULT_CODE_MAP_CHARS
    """The code map's cap; 0 leaves it out."""
    decision_areas: tuple[str, ...] = DEFAULT_DECISION_AREAS
    """The areas a decision in the run note may name (``notes.decision_areas``)."""
    acceptance: tuple[str, str] | None = None
    """The ticket's acceptance case file and the folder the implementer may not change,
    repo-relative; ``None`` when it has no cases."""
    withdrawn_cases: tuple[tuple[str, str], ...] = ()
    """The name and reason of each of its cases SpoolHQ won't run; untrusted."""
    left_problems: tuple[ProductNote, ...] = ()
    """What the reviews of merged tickets left for this one, newest first."""
    asked_before: tuple[ProductNote, ...] = ()
    """What reviews before the last one asked this ticket to fix, newest first."""
    setup: SetupView | None = None
    """Only for the ticket that sets a new stack up."""
    not_installed: str | None = None
    """For every other ticket: the manifest problem that kept install from working before this
    attempt, and install's output (untrusted); None when the packages are installed."""
    ui: UiView | None = None
    """The ticket's part of the UI spec; None for a ticket without a UI."""
    markers: PageMarkers | None = None
    """The marks the page check looks for; None without a UI spec or a smoke command."""
    smoke_by_spoolhq: bool = False
    """The sandbox has no network, so the smoke command is left out of ``commands`` and
    the prompt says SpoolHQ runs it after the attempt (T98)."""
    offline: bool = False
    """The sandbox has no network, so no server or browser starts there (T129)."""
    plan_hidden: bool = False
    """The repository has a plan, and the worktree doesn't show it (T157)."""
    bug_proof: bool = False
    """The ticket fixes a bug, so its tests run on the code without the fix (T146)."""

    def __post_init__(self) -> None:
        if self.max_chars < 1:
            raise ValueError(f"max_chars must be positive, got {self.max_chars}")
        if self.progress_entries < 1 or self.decisions_lines < 1:
            raise ValueError("progress_entries and decisions_lines must be positive")
        if self.code_map_chars < 0:
            raise ValueError(f"code_map_chars must not be negative, got {self.code_map_chars}")


@dataclass(frozen=True)
class RenderedPrompt:
    text: str
    chars: int
    cuts: tuple[str, ...]
    """One note per trimmed input, e.g. ``[trimmed: kept the last 12 of 104 entries]``."""
    template: str
    """``"default"``, or the override's path relative to the workspace."""
