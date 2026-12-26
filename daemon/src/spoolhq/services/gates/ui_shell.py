"""The ``ui_shell`` gate (T109): every page that is due shows its screen inside the one app
shell. It judges the report the smoke command wrote (``ui_report.py``) and starts nothing.
See ``docs/gates.md#pages-and-the-app-shell``.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from spoolhq.services.gates.detail import lines_detail
from spoolhq.services.gates.model import (
    SMOKE,
    UI_SHELL,
    GateResult,
    GateRun,
    GateStatus,
)
from spoolhq.services.gates.secrets import redact
from spoolhq.services.gates.ui_report import DuePage, ReportedPage, one_line

LABEL = "app shell on every page"
NO_SPEC = "the project has no UI spec"
NO_PAGES = "no page is due yet"
MAX_NOTES = 20
LINKS_SHOWN = 12
LINK_CHARS = 40


@dataclass(frozen=True)
class DueUi:
    """What of the UI has to be there now (``runloop/pages.py`` decides)."""

    pages: tuple[DuePage, ...] = ()
    shell_due: bool = False
    shell_existed: bool = False
    """The app had its shell before the plan, so it may not have the marker yet."""
    nothing: str = NO_PAGES
    """Why ``pages`` is empty."""


def check_ui_shell(due: DueUi, commands: GateRun, *, required: bool) -> GateResult:
    """Judge the page report of ``commands``' smoke gate. ``required``
    (``gates.smoke.ui_report``): a passed smoke without a usable report fails."""
    if not due.pages:
        return _not_checked(due.nothing)
    smoke = next((result for result in commands.results if result.name == SMOKE), None)
    if smoke is None or smoke.status is GateStatus.NOT_CHECKED:
        return _not_checked("project.yaml declares no commands.smoke, which opens the pages")
    if smoke.status is not GateStatus.PASSED:
        how = "didn't run" if smoke.status is GateStatus.SKIPPED else "failed"
        return _not_checked(f"the smoke check {how}")
    report = commands.ui_report
    problem = "the smoke command wrote no page report" if report is None else report.problem
    if report is None or problem is not None:
        if not required:
            return _not_checked(f"{problem}")
        must = (
            f"{problem}. gates.smoke.ui_report is true in project.yaml, so `{smoke.command}` "
            "must write what it finds on the pages in SPOOLHQ_UI_PAGES to SPOOLHQ_UI_REPORT"
        )
        return _result(GateStatus.FAILED, [must])
    if due.shell_existed and not any(page.shells for page in report.pages):
        return _not_checked(
            "no page has an element with data-shell. Set it on the root element of the app "
            "shell to have every page checked"
        )
    problems: list[str] = []
    notes: list[str] = []
    fine: list[str] = []
    for page, found in zip(due.pages, report.pages, strict=True):
        wrong, noted, judged = _judge(page, found, due.shell_due)
        problems += wrong
        notes += noted
        if judged and not wrong:
            fine.append(f"✓ {_name(page)}{'' if page.complete else ', not finished yet'}")
    notes += _other_links(due.pages, report.pages)
    if len(notes) > MAX_NOTES:
        notes = [*notes[:MAX_NOTES], f"and {len(notes) - MAX_NOTES} more notes"]
    if problems:
        return _result(GateStatus.FAILED, problems, fine, notes)
    if not fine:
        why = "no page could be judged: none was opened, or the app shell isn't built yet"
        return _not_checked(why, notes)
    return _result(GateStatus.PASSED, [], fine, notes)


def _judge(
    page: DuePage, found: ReportedPage, shell_due: bool
) -> tuple[list[str], list[str], bool]:
    """The page's problems, its notes, and whether anything about it could be judged."""
    name = _name(page)
    if not found.opened:
        said = f"{name} wasn't opened: {found.reason or 'the smoke command gave no reason'}"
        failed = page.complete and not page.has_parameter
        return ([said], [], True) if failed else ([], [said], False)
    problems: list[str] = []
    if shell_due and found.shells == 0:
        problems.append(f"{name} has no element with data-shell: render it inside the app shell")
    elif shell_due and found.shells > 1:
        problems.append(
            f"{name} has {found.shells} elements with data-shell: render it inside one app "
            "shell and keep data-shell only on that shell's root element"
        )
    # The report has only the screens inside a shell, so without one it can't tell.
    if found.shells == 0 or page.screen in found.screens:
        return problems, [], shell_due or found.shells > 0
    shown = ", ".join(f"'{screen}'" for screen in found.screens[:5])
    missing = (
        f'{name} has no element with data-screen="{page.screen}" inside the app shell'
        f"{f' (it shows {shown})' if shown else ''}: set it on the root element of the "
        "screen's content"
    )
    if page.complete:
        return [*problems, missing], [], True
    return problems, [missing], shell_due


def _name(page: DuePage) -> str:
    return f"{one_line(page.route, 120)} (screen '{one_line(page.screen)}')"


def _links(links: Sequence[str]) -> str:
    shown = ", ".join(f"'{one_line(link, LINK_CHARS)}'" for link in links[:LINKS_SHOWN])
    more = len(links) - LINKS_SHOWN
    return (shown or "none") + (f" and {more} more" if more > 0 else "")


def _other_links(pages: Sequence[DuePage], found: Sequence[ReportedPage]) -> list[str]:
    """A note for each page whose links around the screen aren't those of most pages. With no
    such majority there is nothing to compare to."""
    inside = [(page, tuple(f.links)) for page, f in zip(pages, found, strict=True) if f.shells]
    if not inside:
        return []
    usual, count = Counter(links for _, links in inside).most_common(1)[0]
    if count * 2 <= len(inside):
        return []
    return [
        f"{_name(page)} has other links in the app shell than most pages: {_links(links)}; "
        f"most pages: {_links(usual)}"
        for page, links in inside
        if links != usual
    ]


def _not_checked(why: str, notes: Sequence[str] = ()) -> GateResult:
    return _result(GateStatus.NOT_CHECKED, [f"not checked: {why}"], (), notes)


def _result(
    status: GateStatus, first: Sequence[str], fine: Sequence[str] = (), notes: Sequence[str] = ()
) -> GateResult:
    first, notes = [redact(line) for line in first], [redact(note) for note in notes]
    lines = [*first, *fine, *(f"note: {note}" for note in notes)]
    return GateResult(
        name=UI_SHELL,
        command=LABEL,
        status=status,
        exit_code=None,
        duration_s=0.0,
        excerpt="\n".join(lines),
        failing_tests=(),
        output_lines=len(lines),
        output_truncated=False,
        log_path=None,
        # The problems alone: a note that comes or goes is no progress.
        detail=lines_detail(first) if status is GateStatus.FAILED else "",
        notes=tuple(notes),
    )
