"""`spool project`: check a project's settings, and delete a project.

Both are local file operations, so they call the services directly. Deleting needs the
daemon to be stopped: only the daemon knows what works on a project, and it keeps the run
log open. The daemon's lock is held meanwhile, so none starts.
"""

from typing import Annotated

import typer

from spoolhq.cli.common import fail, settings
from spoolhq.core.config import ensure_home, home_dir
from spoolhq.core.daemon_lock import DaemonAlreadyRunning, acquire_daemon_lock
from spoolhq.services.deletion import (
    DeletionRefused,
    DeletionReport,
    Folders,
    check_repo,
    delete_project,
    report,
)
from spoolhq.services.projects import ProjectError, list_workspaces, load_project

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
