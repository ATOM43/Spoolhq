"""`spool project`: check a project's settings, confirm the commands its repository brings,
move its plan and delete a project.

These are local file operations, so they call the services directly; a confirmation goes
through the daemon when it runs, so that a waiting run goes on, and so does a move. Deleting
needs the daemon to be stopped: only the daemon knows what works on a project, and it keeps
the run log open. The daemon's lock is held meanwhile, so none starts.
"""

import sys
from typing import Annotated

import typer

from spoolhq.cli.client import ApiClient, ApiError, DaemonNotRunning
from spoolhq.cli.common import fail, settings
from spoolhq.core.config import Settings, ensure_home, home_dir
from spoolhq.core.daemon_lock import DaemonAlreadyRunning, acquire_daemon_lock
from spoolhq.services.deletion import (
    DeletionRefused,
    DeletionReport,
    Folders,
    check_repo,
    delete_project,
    report,
)
from spoolhq.services.moving import PLACES, MoveRefused, move_plan, preview
from spoolhq.services.projects import (
    ProjectError,
    Unconfirmed,
    confirm,
    list_workspaces,
    load_project,
    open_plan,
    run_data_dir,
    unconfirmed,
)
from spoolhq.services.projects.open_move import Place
from spoolhq.services.runs import RunLog, RunLogError

project_app = typer.Typer(
    name="project",
    help="Check and manage projects.",
    no_args_is_help=True,
)


@project_app.command("validate")
def validate_project(
    name: Annotated[str, typer.Argument(help="Project to check.")],
) -> None:
    """Check a project's project.yaml and print every problem."""
    try:
        load_project(name, projects_dir=settings().projects_dir)
    except ProjectError as exc:
        fail(str(exc))
    typer.echo("valid")


TRUST = "These commands run code from this repository, so confirm only a repository you trust."
BOX = 100
MOVE_TIMEOUT_S = 600.0  # it pushes


def _boxed(text: str, prefix: str) -> str:
    """``text`` in lines of its own, so that a long one can't look like something else."""
    parts = [text[at : at + BOX] for at in range(0, len(text), BOX)] or [""]
    return "\n".join(prefix + part for part in parts)


def _at_a_terminal() -> bool:
    return sys.stdin.isatty()


def _show(found: Unconfirmed) -> None:
    typer.echo(
        "This project's commands come from its repository. Check them before anything runs.\n"
        + TRUST
    )
    for change in found.changes:
        typer.echo("\n" + _boxed(change.name, ""))
        if not found.first:
            before = "not set" if change.before is None else change.before
            typer.echo("  before\n" + _boxed(before, "  | "))
            typer.echo("  after")
        typer.echo(_boxed("removed" if change.after is None else change.after, "  | "))
    typer.echo(f"\nhash: {found.hash}")


@project_app.command("confirm")
def confirm_command(
    name: Annotated[str, typer.Argument(help="Project whose commands to confirm.")],
    shown: Annotated[
        str | None, typer.Option("--hash", help="The hash this command printed; doesn't ask.")
    ] = None,
) -> None:
    """Show what the repository's plan makes this machine do, and confirm it."""
    current = settings()
    try:
        found = unconfirmed(name, open_plan(name, projects_dir=current.projects_dir))
        if found is None:
            typer.echo("nothing to confirm")
            return
        if shown is None:
            _show(found)
            if not _at_a_terminal():
                fail(f"error: to confirm, run: spool project confirm {name} --hash {found.hash}")
            if not typer.confirm("Confirm?"):
                fail("not confirmed; nothing runs")
        body = {"hash": shown or found.hash}
        try:
            with ApiClient.from_settings(current) as client:
                client.post(f"/api/projects/{name}/confirm", body)
        except DaemonNotRunning:
            confirm(name, open_plan(name, projects_dir=current.projects_dir), body["hash"])
    except (ProjectError, ApiError) as exc:
        fail(f"error: {exc}\nsee what it has now: spool project confirm {name}")
    typer.echo("confirmed")


def _move_through_daemon(current: Settings, name: str, to: Place, yes: bool) -> None:
    path = f"/api/projects/{name}/plan/move"
    with ApiClient.from_settings(current, timeout=MOVE_TIMEOUT_S) as client:
        found = client.get(f"{path}?to={to}")
        _ask_to_move(found["question"], found["files"], found["problem"], yes)
        client.post(path, {"to": to})


def _ask_to_move(question: str, files: list[str], problem: str | None, yes: bool) -> None:
    if problem is not None:
        fail(f"error: {problem}")
    for file in files:
        # Names from the repository are untrusted: no control character reaches the terminal.
        typer.echo(f"  {file if file.isprintable() else repr(file)}")
    typer.echo(question)
    if not yes and not typer.confirm("Move the plan?"):
        fail("nothing was moved")


@project_app.command("move-plan")
def move_plan_command(
    name: Annotated[str, typer.Argument(help="Project whose plan to move.")],
    to: Annotated[Place, typer.Option("--to", help="Where the plan goes.")],
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask.")] = False,
) -> None:
    """Move the project's plan into its repository, or back to this machine, with one commit.
    After a move that was cut short, the same command finishes it."""
    current = settings()
    try:
        try:
            _move_through_daemon(current, name, to, yes)
        except DaemonNotRunning:
            with acquire_daemon_lock(ensure_home()):
                found = preview(name, to, projects_dir=current.projects_dir)
                _ask_to_move(found.question, found.files, found.problem, yes)
                workspace = run_data_dir(name, current.projects_dir)
                with RunLog(workspace, daemon_instance="cli") as run_log:
                    move_plan(name, to, projects_dir=current.projects_dir, run_log=run_log)
    except DaemonAlreadyRunning:
        fail("error: the daemon is starting or stopping; try again")
    except (ApiError, MoveRefused, ProjectError, RunLogError) as exc:
        fail(f"error: {exc}")
    typer.echo(f"The plan of '{name}' is {PLACES[to]}")


def _describe(found: DeletionReport, delete_repo: bool) -> list[str]:
    lines = [
        f"Deletes the workspace {found.workspace}",
        f"  {found.tickets} tickets, the run history, "
        f"and {found.worktrees} worktrees with work that isn't merged",
    ]
    if found.kept:
        lines.append(f"  {found.kept} cancelled or discarded runs kept in the repository")
    if not delete_repo:
        return [*lines, f"Keeps the repository {found.repo or '(unknown)'}"]
    lines.append(f"Deletes the repository {found.repo}")
    if found.uncommitted:
        lines.append(f"  warning: {found.uncommitted} uncommitted or untracked files")
    if not found.has_remote:
        lines.append("  warning: it has no remote, so its commits exist only here")
    elif found.unpushed:
        lines.append(f"  warning: {found.unpushed} commits are on no remote")
    return lines


@project_app.command("delete")
def delete_command(
    name: Annotated[str, typer.Argument(help="Project to delete.")],
    delete_repo: Annotated[
        bool, typer.Option("--delete-repo", help="Delete the repository's folder too.")
    ] = False,
    yes: Annotated[
        bool, typer.Option("--yes", help="Don't ask. With --delete-repo it asks anyway.")
    ] = False,
) -> None:
    """Delete a project: its workspace, run history, worktrees and caches. The repository
    stays unless you pass --delete-repo. The daemon must be stopped."""
    current = settings()
    folders = Folders(current.projects_dir, current.worktrees_dir, home_dir())
    try:
        lock = acquire_daemon_lock(ensure_home())
    except DaemonAlreadyRunning:
        fail("error: the daemon is running; delete the project in the app, or stop the daemon")
    with lock:
        if name not in [path.name for path in list_workspaces(current.projects_dir)]:
            fail(f"error: no project {name!r} in {current.projects_dir}")
        found = report(name, folders)
        if delete_repo and found.repo_problem:
            fail(f"error: the repository can't be deleted: {found.repo_problem}")
        for line in _describe(found, delete_repo):
            typer.echo(line)
        typed = name if yes and not delete_repo else typer.prompt("Type the project's name")
        if typed != name:
            fail("error: that isn't the project's name; nothing was deleted")
        if delete_repo:
            try:
                check_repo(name, folders, typed)  # again: the question may have waited
            except DeletionRefused as exc:
                fail(f"error: {exc}")
        outcome = delete_project(name, folders, delete_repo=delete_repo, close=lambda: None)
    for path in outcome.deleted:
        typer.echo(f"deleted {path}")
    if outcome.left:
        fail("\n".join(f"error: couldn't delete {path}" for path in outcome.left))
    typer.echo(f"Project '{name}' deleted")
