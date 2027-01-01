"""`spool context draft|confirm|show`: draft an existing project's CONTEXT.md from its code,
and confirm it. The daemon does the work, so it must be running."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

import typer

from spoolhq.cli.client import ApiClient, ApiError
from spoolhq.cli.common import fail, settings

context_app = typer.Typer(
    name="context",
    help="Describe an existing project in CONTEXT.md, from its code.",
    no_args_is_help=True,
)

ProjectArg = Annotated[str, typer.Argument(help="Project name.")]
POLL_S = 1.0
TIMEOUT_S = 150.0
"""Confirming fetches, commits and pushes."""
STEPS = {
    "graphify": "getting Graphify",
    "code_map": "mapping the code",
    "read": "reading the project",
}
STATES = {
    "missing": "no text yet",
    "unconfirmed": "not confirmed yet, so no agent gets a draft from the code",
    "confirmed": "confirmed",
}


def _client() -> ApiClient:
    return ApiClient.from_settings(settings(), timeout=TIMEOUT_S)


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except ApiError as exc:
        fail(f"error: {exc}")


def _beside(view: dict[str, Any]) -> list[str]:
    """What isn't in the text: of the features, and what the code doesn't show."""
    lines = []
    for key, title in (("shortened", "Shortened to fit"), ("left_out", "Left out")):
        if view[key]:
            lines.append(f"{title}, in full:")
            lines += [f"  {feature['name']}: {feature['what']}" for feature in view[key]]
    if view["unconfirmed"]:
        lines.append("Couldn't be confirmed in the code:")
    for claim in view["unconfirmed"]:
        source = f" ({claim['source']})" if claim["source"] else ""
        lines.append(f"  {claim['claim']}{source}: {claim['why']}")
    return lines


def _follow(client: ApiClient, base: str, job: dict[str, Any]) -> dict[str, Any]:
    """Print each step and note as it comes; the context once the job ended."""
    step, told = None, 0
    while True:
        if job["state"] == "running" and job["step"] != step:
            step = job["step"]
            typer.echo(f"{STEPS[step]}…", err=True)
        for note in job["notes"][told:]:
            typer.echo(f"note: {note}", err=True)
        told = len(job["notes"])
        if job["state"] != "running":
            view: dict[str, Any] = client.get(base)
            return {**view, "job": job}
        time.sleep(POLL_S)
        job = client.get(base)["job"]


@context_app.command("draft")
def draft_command(
    project: ProjectArg,
    replace: Annotated[
        bool, typer.Option("--replace", help="Don't ask before a text of yours is replaced.")
    ] = False,
) -> None:
    """Draft CONTEXT.md from the code with the planner's model. Nothing in the repository runs
    or changes. Ctrl+C cancels."""
    base = f"/api/projects/{project}/context"
    started = False
    with _errors(), _client() as client:
        try:
            if client.get(base)["edited"] and not replace:
                if not typer.confirm("A new draft replaces the text you wrote. Go on?"):
                    fail("not drafted")
                replace = True
            job = client.post(f"{base}/draft", {"replace": replace})
            started = True
            view = _follow(client, base, job)
        except KeyboardInterrupt:
            if started:
                client.post(f"{base}/draft/cancel")
            fail("cancelled")
        if view["job"]["state"] != "succeeded":
            fail(f"error: {view['job']['error'] or 'drafting was ' + view['job']['state']}")
        if view["job"]["kept"]:
            return
        typer.echo(client.get(f"/api/projects/{project}/spec")["content"], nl=False)
    for line in _beside(view):
        typer.echo(line)
    typer.echo(f"Read it, correct it, then: spool context confirm {project}", err=True)


@context_app.command("confirm")
def confirm_command(
    project: ProjectArg,
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask before the commit.")] = False,
) -> None:
    """Confirm CONTEXT.md, so that agents get it. With the plan in the repository this commits
    it, and pushes it when there is a remote."""
    base = f"/api/projects/{project}/context"
    with _errors(), _client() as client:
        view = client.get(base)
        if view["state"] == "confirmed":
            typer.echo("CONTEXT.md is confirmed already")
            return
        if (branch := view["commits_to"]) is not None:
            pushes = " and pushes it" if view["pushes"] else ""
            typer.echo(f"SpoolHQ commits CONTEXT.md to {branch}{pushes}.")
            typer.echo("In a public repository everyone can read it.")
            if not yes and not typer.confirm("Go on?"):
                fail("not confirmed")
        client.post(f"{base}/confirm", {"etag": view["etag"]})
    typer.echo("confirmed CONTEXT.md")


@context_app.command("show")
def show_command(project: ProjectArg) -> None:
    """Show CONTEXT.md, whether it is confirmed, what didn't fit, and what the code
    doesn't show."""
    with _errors(), _client() as client:
        view = client.get(f"/api/projects/{project}/context")
        text = client.get(f"/api/projects/{project}/spec")["content"]
    typer.echo(f"CONTEXT.md: {STATES[view['state']]}")
    if view["commit"]:
        typer.echo(f"drafted from the code of {view['commit'][:7]}")
    if view["offered"]:
        typer.echo(f"SpoolHQ can draft it from the code: spool context draft {project}")
    for line in _beside(view):
        typer.echo(line)
    if view["state"] != "missing":
        typer.echo("")
        typer.echo(text, nl=False)
