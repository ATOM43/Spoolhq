"""`spool gates run`: run a project's install, lint, test and smoke gates in a folder, and
judge what the smoke command says about the UI's pages.

It calls the service directly, like the other local commands. The logs go to a new
temporary folder, whose path is printed.
"""

import tempfile
from pathlib import Path
from typing import Annotated

import typer

from spoolhq.cli.common import fail, settings
from spoolhq.core.config import home_dir
from spoolhq.services.gates import (
    GATE_OK,
    UI_SHELL,
    GateResult,
    GateRun,
    GateStatus,
    SandboxError,
    Unsandboxed,
    check_ui_shell,
    run_gates,
)
from spoolhq.services.projects import ProjectError, settings_to_run
from spoolhq.services.runloop import due_ui, sandbox
from spoolhq.services.tickets import TicketError

gates_app = typer.Typer(
    name="gates",
    help="Run a project's quality gates.",
    no_args_is_help=True,
)


def describe(result: GateResult) -> str:
    """``✓ lint  just lint  4.2 s`` or ``✗ test  just test  exit 1  12.8 s``."""
    if result.name == UI_SHELL:  # no command and no time of its own
        if result.status is GateStatus.NOT_CHECKED:
            return f"- {result.name}  {result.excerpt.splitlines()[0]}"
        passed = result.status is GateStatus.PASSED
        return f"{'✓' if passed else '✗'} {result.name}  {result.command}"
    if result.status is GateStatus.SKIPPED:
        why = result.excerpt or "skipped"  # the format gate's says no command is declared
        return "  ".join(part for part in (f"- {result.name}", result.command, why) if part)
    if result.status is GateStatus.NOT_CHECKED:
        return f"- {result.name}  not checked (no command declared)"
    if result.status is GateStatus.PASSED:
        return f"✓ {result.name}  {result.command}  {result.duration_s:.1f} s"
    detail = {
        GateStatus.FAILED: f"exit {result.exit_code}",
        GateStatus.TIMED_OUT: "timed out",
        GateStatus.ERROR: "error",
    }[result.status]
    return f"✗ {result.name}  {result.command}  {detail}  {result.duration_s:.1f} s"


@gates_app.command("run")
def run_command(
    project: Annotated[str, typer.Argument(help="Project name.")],
    path: Annotated[
        Path | None,
        typer.Option(help="Folder to run the gates in (default: the project's repository)."),
    ] = None,
) -> None:
    """Run install, format_check, lint, test and smoke and check the UI's pages; exit 1
    unless all pass.

    Never runs a project's format command, which would rewrite files."""
    try:
        project_settings = settings_to_run(project, projects_dir=settings().projects_dir)
        due = due_ui(project_settings, settings().projects_dir)
    except (ProjectError, TicketError) as exc:
        fail(f"error: {exc}")
    folder = path if path is not None else project_settings.repo_path
    if not folder.is_dir():
        fail(f"error: not a folder: {folder}")

    log_dir = Path(tempfile.mkdtemp(prefix="spoolhq-gates-"))
    typer.echo(f"logs: {log_dir}")
    chosen = sandbox.gate_sandbox(project_settings, home_dir())
    if isinstance(chosen, Unsandboxed):
        typer.echo(f"no sandbox: {chosen.reason}")
    else:
        typer.echo("sandbox: bubblewrap")
    try:
        run = run_gates(
            folder,
            project_settings.commands.model_dump(),
            project_settings.gates.command_timeouts(),
            log_dir,
            sandbox=chosen,
            smoke_enabled=project_settings.gates.smoke.enabled,
            ui_pages=due.pages,
        )
    except SandboxError as exc:
        fail(f"error: {exc}")
    pages = check_ui_shell(due, run, required=project_settings.gates.smoke.ui_report)
    run = GateRun((*run.results, pages))
    print_run(run)
    if not run.passed:
        raise typer.Exit(code=1)


def print_run(run: GateRun) -> None:
    """One line per gate, with the pages below a passed ``ui_shell`` and its notes below one that
    couldn't check, then each failure's excerpt and failing tests."""
    for result in run.results:
        typer.echo(describe(result))
        if result.name == UI_SHELL and result.status in GATE_OK:
            lines = result.excerpt.splitlines()
            for line in lines[1:] if result.status is GateStatus.NOT_CHECKED else lines:
                typer.echo(f"    {line}")
    for result in run.results:
        if result.status in GATE_OK:
            continue
        typer.echo(f"\n── {result.name} ──\n{result.excerpt}")
        if result.failing_tests:
            typer.echo("failing tests:")
            for name in result.failing_tests:
                typer.echo(f"  {name}")
