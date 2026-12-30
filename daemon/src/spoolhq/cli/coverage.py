"""`spool coverage reset`: lower a project's coverage high-water mark.

The one way to lower the mark by hand, for a person only: no API route does it, and it
refuses to run inside a run. It writes to ``state.db`` directly, so the daemon need not
be running.
"""

import os
import sys
from pathlib import Path
from typing import Annotated

import typer

from spoolhq.cli.common import fail, settings
from spoolhq.cli.runs import _run_log
from spoolhq.core.agent_policy import IN_RUN_VAR
from spoolhq.services.projects import ProjectError, load_project, run_data_dir
from spoolhq.services.runs import (
    RunLog,
    RunLogError,
    mark_after_reset,
    mark_move,
    mark_text,
    merged_totals,
    reset_mark,
)

coverage_app = typer.Typer(
    name="coverage",
    help="The coverage high-water mark tickets are measured against.",
    no_args_is_help=True,
)


@coverage_app.callback()
def coverage() -> None:
    """Keeps ``reset`` a subcommand while it is the only one."""


@coverage_app.command("reset")
def reset_command(
    project: Annotated[str, typer.Argument(help="Project name.")],
    reason: Annotated[str | None, typer.Option(help="Why; recorded with the reset.")] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask for confirmation.")] = False,
) -> None:
    """Lower the mark to the last merge's coverage or, when that already is the mark,
    clear it so the next merge sets it. Recorded in the run history."""
    current = settings()
    worktrees = current.worktrees_dir.resolve()
    if IN_RUN_VAR in os.environ or Path.cwd().resolve().is_relative_to(worktrees):
        fail("error: a run can't reset the coverage mark; run this yourself, outside a worktree")
    try:
        gates = load_project(project, projects_dir=current.projects_dir).gates
        workspace = run_data_dir(project, current.projects_dir)
    except ProjectError as exc:
        fail(f"error: {exc}")
    with _run_log(workspace) as run_log:
        totals = merged_totals(run_log, gates.coverage_window) if run_log is not None else []
    if not totals:
        typer.echo(f"'{project}' has no coverage mark; nothing to reset.")
        return
    before, after = max(totals), mark_after_reset(totals)
    merges = "the last merge" if len(totals) == 1 else f"the best of the last {len(totals)} merges"
    typer.echo(f"Coverage mark of '{project}': {mark_text(before)} ({merges})")
    if after is None:
        floor = gates.coverage_floor
        then = f"; until then only the floor ({floor:g}%) applies" if floor else ""
        typer.echo(f"After the reset: none, the next merge sets it{then}")
    else:
        typer.echo(f"After the reset: {mark_text(after)} (the last merge)")
    if not yes:
        if not sys.stdin.isatty():
            fail("error: not a terminal, so nothing was reset; pass --yes to confirm")
        typer.confirm("Reset the mark?", abort=True)
    try:
        with RunLog(workspace, daemon_instance="cli") as writable:
            event = reset_mark(writable, before, after, " ".join((reason or "").split()) or None)
    except (RunLogError, ValueError) as exc:
        fail(f"error: {exc}")
    typer.echo(f"Reset: {mark_move(event.payload)}")
