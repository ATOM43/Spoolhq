"""`spool feature`: describe one feature in a brief, plan only that, or change it.

These call the services directly, like `spool plan`; the daemon is not needed.
"""

import sys
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from spoolhq.cli.common import fail, settings, table
from spoolhq.cli.plan import generate
from spoolhq.services.planner import (
    Feature,
    PlannerError,
    add_feature,
    edit_feature,
    get_feature,
    list_features,
)
from spoolhq.services.projects import ProjectError
from spoolhq.services.scheduler import SchedulerError
from spoolhq.services.tickets import TicketError, TicketValidationError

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
    if found.features:
        for line in table([("ID", "STATE", "TICKETS", "TITLE"), *map(_line, found.features)]):
            typer.echo(line)
    else:
        typer.echo("no features")
    for file in found.invalid:
        for error in file.errors:
            typer.echo(f"error: {error}", err=True)


@feature_app.command("show")
def show_command(project: ProjectArg, feature: IdArg) -> None:
    """A feature's brief, its state and its tickets."""
    try:
        found = get_feature(project, feature, projects_dir=settings().projects_dir)
    except ERRORS as exc:
        _failed(exc)
    brief = found.brief
    typer.echo(f"{brief.id} · {brief.title}")
    typer.echo(f"state: {found.state}; created: {brief.created}")
    typer.echo(f"tickets: {', '.join(found.tickets) or 'none'}")
    typer.echo(f"\n{brief.text}")


@feature_app.command("edit")
def edit_command(
    project: ProjectArg,
    feature: IdArg,
    file: Annotated[str, typer.Option("--file", help="The new text; - is the standard input.")],
) -> None:
    """Replace the text of a brief that isn't approved yet."""
    text = _text(file)
    try:
        edit_feature(project, feature, text, projects_dir=settings().projects_dir)
    except ERRORS as exc:
        _failed(exc)
    typer.echo(f"changed {feature}")


@feature_app.command("plan")
def plan_command(project: ProjectArg, feature: IdArg) -> None:
    """Run the planner on one feature's brief and write draft tickets, as
    `spool plan generate` does for the whole product."""
    generate(project, feature=feature)
