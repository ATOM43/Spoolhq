"""`spool feature`: describe one feature in a brief, plan only that, change or discard it.

These call the services directly, like `spool plan`; the daemon is not needed.
"""

import sys
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from spoolhq.cli.common import fail, settings, table
from spoolhq.cli.plan import generate
from spoolhq.core.config import home_dir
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
    list_features,
)
from spoolhq.services.projects import ProjectError
from spoolhq.services.runloop import FeatureStatus, feature_status
from spoolhq.services.scheduler import SchedulerError
from spoolhq.services.tickets import TicketError, TicketValidationError, without_control

feature_app = typer.Typer(
    name="feature",
    help="Describe a feature in a brief and plan only that.",
    no_args_is_help=True,
)

ProjectArg = Annotated[str, typer.Argument(help="Project name.")]
IdArg = Annotated[str, typer.Argument(help="Feature id, like F01.")]
ERRORS = (PlannerError, ProjectError, SchedulerError, TicketError, OSError)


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


@feature_app.command("add")
def add_command(
    project: ProjectArg,
    title: Annotated[str, typer.Option("--title", help="One line, at most 80 characters.")],
    file: Annotated[
        str | None, typer.Option("--file", help="The text as markdown; - is the standard input.")
    ] = None,
) -> None:
    """Write a feature's brief: what it must do, in your own words."""
    text = _text(file)
    try:
        brief = add_feature(project, title, text, projects_dir=settings().projects_dir)
    except ERRORS as exc:
        _failed(exc)
    typer.echo(f"added {brief.id} · {brief.title}")
    typer.echo(f"plan it: spool feature plan {project} {brief.id}")


@feature_app.command("list")
def list_command(project: ProjectArg) -> None:
    """Every feature with its state and its tickets."""
    try:
        found = list_features(project, projects_dir=settings().projects_dir)
    except ERRORS as exc:
        _failed(exc)
    rows = [*map(_line, found.features)]
    rows += [(f.id, f.state, ", ".join(f.tickets), f.error) for f in found.gone]
    if rows:
        for line in table([("ID", "STATE", "TICKETS", "TITLE"), *rows]):
            typer.echo(line)
    else:
        typer.echo("no features")
    for file in found.invalid:
        for error in file.errors:
            typer.echo(f"error: {error}", err=True)


@feature_app.command("show")
def show_command(project: ProjectArg, feature: IdArg) -> None:
    """A feature's brief, its state and its tickets, and what stands in the way of planning,
    editing and discarding it."""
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
    title: Annotated[str | None, typer.Option("--title", help="The new title.")] = None,
    file: Annotated[
        str | None, typer.Option("--file", help="The new text; - is the standard input.")
    ] = None,
) -> None:
    """Replace the title, the text or both of a brief that isn't approved yet."""
    if title is None and file is None:
        fail("error: nothing to change; pass --title, --file or both")
    text = _text(file) if file is not None else None
    try:
        edit_feature(project, feature, text, title=title, projects_dir=settings().projects_dir)
    except ERRORS as exc:
        _failed(exc)
    typer.echo(f"changed {feature}")


@feature_app.command("plan")
def plan_command(project: ProjectArg, feature: IdArg) -> None:
    """Run the planner on one feature's brief and write draft tickets, as
    `spool plan generate` does for the whole product."""
    generate(project, feature=feature)


def _question(found: FeatureDetail) -> str:
    """Names the draft files when the title isn't that of the one draft."""
    drafts, brief = found.drafts, found.brief
    name = ", ".join(file if file.isprintable() else repr(file) for file in drafts.briefs)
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


@feature_app.command("discard")
def discard_command(
    project: ProjectArg,
    feature: IdArg,
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask.")] = False,
) -> None:
    """Remove a feature that isn't approved: its brief and all its drafts, edited ones too. The
    UI draft is then as it was before the feature."""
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
