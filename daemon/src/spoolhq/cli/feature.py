"""`spool feature` and `spool bug`: describe one feature in a brief or report one bug, plan only
that, change or discard it. Both are the same commands, but for what they ask for.

These call the services directly, like `spool plan`; the daemon is not needed.
"""

import sys
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Annotated, NoReturn

import typer

from spoolhq.cli.common import fail, settings, table
from spoolhq.cli.plan import generate
from spoolhq.core.config import home_dir
from spoolhq.core.ids import BRIEF_ID_RE, BriefKind, brief_kind
from spoolhq.services.planner import (
    Feature,
    FeatureDetail,
    PlannerError,
    add_feature,
    and_list,
    check_discardable,
    discard_feature,
    edit_feature,
    feature_detail,
    get_feature,
    list_features,
)
from spoolhq.services.projects import ProjectError
from spoolhq.services.runloop import FeatureStatus, feature_status
from spoolhq.services.scheduler import SchedulerError
from spoolhq.services.tickets import Report, TicketError, TicketValidationError, without_control

feature_app = typer.Typer(
    name="feature",
    help="Describe a feature in a brief and plan only that.",
    no_args_is_help=True,
)
bug_app = typer.Typer(
    name="bug",
    help="Report a bug and plan only its fix.",
    no_args_is_help=True,
)

ProjectArg = Annotated[str, typer.Argument(help="Project name.")]
IdArg = Annotated[str, typer.Argument(help="Its id, like F01 or B01.")]
Title = Annotated[str, typer.Option("--title", help="One line, at most 80 characters.")]
NewTitle = Annotated[str | None, typer.Option("--title", help="The new title.")]
ERRORS = (PlannerError, ProjectError, SchedulerError, TicketError, OSError)


def _check_kind(brief: str, kind: BriefKind) -> None:
    """An id that is none is the service's to refuse."""
    if BRIEF_ID_RE.fullmatch(brief) and (other := brief_kind(brief)) != kind:
        fail(f"error: {brief} is a {other}. Use spool {other}")


def _text(file: str | None) -> str:
    """The brief's text from a file, or from the standard input with ``-`` or nothing."""
    try:
        if file is None or file == "-":
            if file is None and sys.stdin.isatty():
                typer.echo("Describe the feature, then press Ctrl+D:", err=True)
            return sys.stdin.read()
        return Path(file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        fail(f"error: cannot read the text: {exc}")


def _failed(exc: Exception) -> NoReturn:
    if isinstance(exc, TicketValidationError):
        fail("\n".join(f"error: {error}" for error in exc.errors))
    fail(f"error: {exc}")


def _status(project: str, feature: str) -> FeatureStatus:
    try:
        return feature_status(
            project, feature, projects_dir=settings().projects_dir, home=home_dir()
        )
    except ERRORS as exc:
        _failed(exc)


def _at_a_terminal() -> bool:
    return sys.stdin.isatty()


def _line(feature: Feature) -> tuple[str, ...]:
    brief = feature.brief
    return (brief.id, feature.state, ", ".join(feature.tickets) or "-", brief.title)


def _add(project: str, title: str, text: str, kind: BriefKind) -> None:
    try:
        brief = add_feature(project, title, text, kind=kind, projects_dir=settings().projects_dir)
    except ERRORS as exc:
        _failed(exc)
    typer.echo(f"added {brief.id} · {brief.title}")
    typer.echo(f"plan it: spool {kind} plan {project} {brief.id}")


@feature_app.command("add")
def add_command(
    project: ProjectArg,
    title: Title,
    file: Annotated[
        str | None, typer.Option("--file", help="The text as markdown; - is the standard input.")
    ] = None,
) -> None:
    """Write a feature's brief: what it must do, in your own words."""
    _add(project, title, _text(file), "feature")


Happened = Annotated[str | None, typer.Option("--happened", help="What happened.")]
Expected = Annotated[str | None, typer.Option("--expected", help="What should have happened.")]
Steps = Annotated[str | None, typer.Option("--steps", help="How to get there; optional.")]
ReportFile = Annotated[
    str | None,
    typer.Option(
        "--file",
        help="Instead of the three: a markdown file with the headings ## What happened, "
        "## What should have happened and ## How to get there; - is the standard input.",
    ),
]


def _check_one_source(file: str | None, *fields: str | None) -> None:
    if file is not None and any(field is not None for field in fields):
        fail("error: pass --file or the fields, not both")


@bug_app.command("add")
def add_bug_command(
    project: ProjectArg,
    title: Title,
    happened: Happened = None,
    expected: Expected = None,
    steps: Steps = None,
    file: ReportFile = None,
) -> None:
    """Report one bug: what happened, and what should have happened."""
    _check_one_source(file, happened, expected, steps)
    report = Report(happened or "", expected or "", steps or "")
    _add(project, title, report.text if file is None else _text(file), "bug")


def _list(project: str, kind: BriefKind) -> None:
    try:
        found = list_features(project, projects_dir=settings().projects_dir).of_kind(kind)
    except ERRORS as exc:
        _failed(exc)
    rows = [*map(_line, found.features)]
    rows += [(f.id, f.state, ", ".join(f.tickets), f.error) for f in found.gone]
    if rows:
        for line in table([("ID", "STATE", "TICKETS", "TITLE"), *rows]):
            typer.echo(line)
    else:
        typer.echo(f"no {kind}s")
    for file in found.invalid:
        for error in file.errors:
            typer.echo(f"error: {error}", err=True)


def _show(project: str, feature: str) -> None:
    status = _status(project, feature)
    found, brief = status.detail, status.detail.brief
    typer.echo(f"{found.id} · {brief.title}" if brief else found.id)
    typer.echo(f"state: {found.state}" + (f"; created: {brief.created}" if brief else ""))
    typer.echo(f"tickets: {', '.join(found.tickets) or 'none'}")
    for error in found.errors:
        typer.echo(f"error: {error}")
    for action, reason in (
        ("planned", status.plan_blocked),
        ("edited", status.edit_blocked),
        ("discarded", status.discard_blocked),
    ):
        if reason is not None:
            typer.echo(f"can't be {action}: {without_control(reason)}")
    if brief is not None:  # it may come from a repository
        typer.echo(f"\n{without_control(brief.text)}")


@feature_app.command("edit")
def edit_command(
    project: ProjectArg,
    feature: IdArg,
    title: NewTitle = None,
    file: Annotated[
        str | None, typer.Option("--file", help="The new text; - is the standard input.")
    ] = None,
) -> None:
    """Replace the title, the text or both of a brief that isn't approved yet."""
    _check_kind(feature, "feature")
    if title is None and file is None:
        fail("error: nothing to change; pass --title, --file or both")
    _edit(project, feature, title, _text(file) if file is not None else None)


def _edit(
    project: str, feature: str, title: str | None, text: str | None, etag: str | None = None
) -> None:
    try:
        edit_feature(
            project,
            feature,
            text,
            title=title,
            if_match=etag,
            projects_dir=settings().projects_dir,
        )
    except ERRORS as exc:
        _failed(exc)
    typer.echo(f"changed {feature}")


@bug_app.command("edit")
def edit_bug_command(
    project: ProjectArg,
    bug: IdArg,
    title: NewTitle = None,
    happened: Happened = None,
    expected: Expected = None,
    steps: Steps = None,
    file: ReportFile = None,
) -> None:
    """Replace the title or parts of a report that isn't approved yet. An empty --steps removes
    them."""
    _check_kind(bug, "bug")
    _check_one_source(file, happened, expected, steps)
    given = {"happened": happened, "expected": expected, "steps": steps}
    changes = {name: value for name, value in given.items() if value is not None}
    if title is None and file is None and not changes:
        fail("error: nothing to change; pass --title, a part of the report or --file")
    if not changes:
        _edit(project, bug, title, _text(file) if file is not None else None)
        return
    try:
        old = get_feature(project, bug, projects_dir=settings().projects_dir).brief
    except ERRORS as exc:
        _failed(exc)
    assert old.report is not None  # noqa: S101 - it is a bug
    _edit(project, bug, title, replace(old.report, **changes).text, old.etag)


def _question(found: FeatureDetail) -> str:
    """Names the draft files when the title isn't that of the one draft."""
    drafts, brief = found.drafts, found.brief
    files = [PurePosixPath(path).name for path in drafts.briefs]
    name = ", ".join(file if file.isprintable() else repr(file) for file in files)
    if brief is not None and not brief.committed:
        name = brief.title
    count, edited = len(drafts.tickets), drafts.edited
    what = f" and its {count} draft{'' if count == 1 else 's'}" if count else ""
    title = f" · {name}" if name else ""  # its brief is gone
    question = f"Discard {found.id}{title}{what}?"
    if edited:
        were = "was" if len(edited) == 1 else "were"
        question += f" {len(edited)} {were} edited by you: {and_list(edited)}."
    return question


def _discard(project: str, feature: str, yes: bool) -> None:
    projects_dir = settings().projects_dir
    try:
        check_discardable(project, feature, projects_dir=projects_dir)
        found = feature_detail(project, feature, projects_dir=projects_dir)
        if not yes:
            if not _at_a_terminal():
                fail("error: not a terminal, so nothing was discarded; pass --yes to confirm")
            if not typer.confirm(_question(found)):
                fail("not discarded")
        gone = discard_feature(project, feature, found.drafts.edited, projects_dir=projects_dir)
    except ERRORS as exc:
        _failed(exc)
    other = [name for name in gone.edited if name not in gone.tickets]  # an edited UI.md
    typer.echo(f"discarded {', '.join([feature, *gone.tickets, *other])}")


def _add_shared(app: typer.Typer, kind: BriefKind) -> None:
    """The commands that are the same for both kinds."""

    @app.command("list", help=f"Every {kind} with its state and its tickets.")
    def list_command(project: ProjectArg) -> None:
        _list(project, kind)

    @app.command("show")
    def show_command(project: ProjectArg, brief: IdArg) -> None:
        """Its brief, its state and its tickets, and what stands in the way of planning, editing
        and discarding it."""
        _check_kind(brief, kind)
        _show(project, brief)

    @app.command("plan")
    def plan_command(project: ProjectArg, brief: IdArg) -> None:
        """Run the planner on its brief and write draft tickets, as `spool plan generate` does
        for the whole product."""
        _check_kind(brief, kind)
        generate(project, feature=brief)

    @app.command("discard")
    def discard_command(
        project: ProjectArg,
        brief: IdArg,
        yes: Annotated[bool, typer.Option("--yes", help="Don't ask.")] = False,
    ) -> None:
        """Remove one that isn't approved: its brief and all its drafts, edited ones too. The UI
        draft is then as it was before."""
        _check_kind(brief, kind)
        _discard(project, brief, yes)


_add_shared(feature_app, "feature")
_add_shared(bug_app, "bug")
