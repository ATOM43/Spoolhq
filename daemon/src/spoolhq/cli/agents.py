"""`spool agents`: the agent backends on this machine and whether they can run.

Read-only and local: it asks each backend to detect itself and never starts an agent.
Exits 0 even when nothing is installed; the output says what to do instead. With
``--project``, it shows the backend, model, effort and endpoint each of that project's roles uses
and whether the role is ready to run.
"""

import os
import sys
from pathlib import Path
from typing import Annotated

import typer

from spoolhq.cli.common import fail, settings
from spoolhq.core.config import home_dir
from spoolhq.core.search_path import extend_process_path
from spoolhq.services.agents import (
    READ_ONLY_SHELL,
    BackendInfo,
    available_runners,
    temp_worktree_refusal,
)
from spoolhq.services.codegraph import Status, megabytes, status
from spoolhq.services.endpoints.resolve import role_endpoint, role_problem
from spoolhq.services.projects import Agents, ProjectError, Role, load_project

ROLES: tuple[Role, ...] = ("planner", "implementer", "reviewer")

NONE = "-"
LOGIN_COMMANDS = {"codex-cli": "codex login", "claude-agent-sdk": "spool secrets set anthropic"}
CLAUDE_LOGIN = (
    "claude auth login; or start SpoolHQ with CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY set"
)
LOGIN_SOURCES = {
    "saved": "saved login",
    "oauth_token": "login from CLAUDE_CODE_OAUTH_TOKEN",
    "api_key": "key from ANTHROPIC_API_KEY",
}


def describe(info: BackendInfo) -> list[str]:
    """The lines `spool agents` prints for one backend."""
    lines = [info.name]
    if not info.installed:
        lines.append("  installed  no")
        lines.append(f"  {info.reason}")
        return lines
    lines.append(f"  installed  yes ({info.version or NONE})")
    if info.path:
        lines.append(f"  path       {info.path}")
    if info.logged_in:
        source = f", {LOGIN_SOURCES[info.login_source]}" if info.login_source else ""
        lines.append(f"  login      yes ({info.auth_method or NONE}, {info.billing}{source})")
    elif info.login_problem:
        lines.append(f"  login      {info.login_problem}")
    else:
        lines.append(f"  login      no (run: {LOGIN_COMMANDS.get(info.name, CLAUDE_LOGIN)})")
    if info.policy_enforceable:
        lines.append("  policy     yes (enforceable)")
    else:
        lines.append(f"  policy     no: {info.reason}")
    for role, parts in info.policy_parts.items():
        enforced = ", ".join(f"{part} {'yes' if ok else 'no'}" for part, ok in parts.items())
        lines.append(f"  {role:<12} {enforced}")
    if info.name in READ_ONLY_SHELL:
        lines.append("  warning    as reviewer or planner it can run read-only shell commands")
    return lines


def describe_graphify(found: Status) -> str:
    """SpoolHQ's own Graphify, which makes the code map in prompts."""
    if found.size is None:
        return "Graphify · not available on this system"
    if found.state == "ready":
        return f"Graphify {found.version} · ready"
    size = megabytes(found.size)
    return f"Graphify {found.version} · is downloaded when it is first needed ({size})"


def describe_worktrees(worktrees_dir: Path) -> str:
    """Codex's line for the configured worktrees folder: refused under a temp folder."""
    refused = temp_worktree_refusal(worktrees_dir, os.environ)
    return f"  worktrees  no: {refused}" if refused else f"  worktrees  ok ({worktrees_dir})"


def describe_roles(agents: Agents, home: Path, worktrees_dir: Path | None = None) -> list[str]:
    """One line per role: its backend, the model it uses and where that comes from (the
    role, its backend, or the backend's own default), its effort level, the endpoint,
    and ``ready`` or why a run would refuse it (T79)."""
    lines = []
    detected: dict[tuple[str, str | None], BackendInfo] = {}
    for role in ROLES:
        name = agents.backend_for(role)
        backend = agents.backends.get(name)
        chosen, source = agents.model_for(role)
        model = f"{chosen} (from {source})" if chosen else "default"
        effort = agents.effort_for(role) or "model's default"
        endpoint = backend.base_url if backend and backend.base_url else "default"
        endpoint = role_endpoint(agents, role) or endpoint
        where = None if role == "planner" else worktrees_dir
        problem = role_problem(agents, role, home, where, detected=detected)
        state = "ready" if problem is None else f"not ready: {problem}"
        lines.append(
            f"{role:<12} {name}  model: {model}  effort: {effort}  endpoint: {endpoint}  {state}"
        )
    return lines


def agents_command(
    project: Annotated[
        str | None, typer.Option(help="Show which backend each of this project's roles uses.")
    ] = None,
) -> None:
    """List the agent backends (installed, version, login, whether the policy holds) and
    the state of SpoolHQ's own Graphify, for the code map."""
    # The folders the daemon adds at start, so this shows what it would find.
    extend_process_path(settings().extra_path, sys.platform)
    if project is not None:
        try:
            agents = load_project(project, projects_dir=settings().projects_dir).agents
        except ProjectError as exc:
            fail(f"error: {exc}")
        for line in describe_roles(agents, home_dir(), settings().worktrees_dir):
            typer.echo(line)
        for line in agents.shell_warnings():
            typer.echo(line, err=True)
        return
    for index, runner in enumerate(available_runners()):
        if index:
            typer.echo("")
        info = runner.detect()
        lines = describe(info)
        if info.name == "codex-cli" and info.installed:
            lines.append(describe_worktrees(settings().worktrees_dir))
        for line in lines:
            typer.echo(line)
    typer.echo("")
    typer.echo(describe_graphify(status(home_dir())))
