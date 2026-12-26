"""`spool run`: start, follow, pause, resume, cancel, approve, reject and discard runs in
the daemon.

The daemon owns the loop, so these commands only call its API. `next` and `all` start
a run and then print one line per phase change until it ends; Ctrl-C detaches and
leaves the run going.
"""

import time
from enum import StrEnum
from typing import Annotated, Any

import typer

from spoolhq.cli.client import ApiClient, ApiError
from spoolhq.cli.common import fail, settings

run_app = typer.Typer(
    name="run",
    help="Run tickets with the coding agent (the daemon must be running).",
    no_args_is_help=True,
)

ProjectArg = Annotated[str, typer.Argument(help="Project name.")]
RunOption = Annotated[
    int | None, typer.Option("--run", help="Run id (default: the project's current run).")
]
POLL_S = 1.0
# Starting a run creates its worktree; give the daemon more than the default 5 s.
TIMEOUT_S = 60.0
DETACHED = "run continues in the daemon; spool run status to check"
SHORT_SHA = 7


def _client() -> ApiClient:
    return ApiClient.from_settings(settings(), timeout=TIMEOUT_S)


def _base(project: str) -> str:
    return f"/api/projects/{project}"


def _call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    try:
        with _client() as client:
            return client.post(path, body) if method == "POST" else client.get(path)
    except ApiError as exc:
        fail(f"error: {exc}")


def _follow(project: str) -> None:
    """Print new phase lines once per POLL_S until no worker is on the run."""
    seen = 0
    try:
        while True:
            current = _call("GET", f"{_base(project)}/runs/current")
            for phase in current["phases"]:
                if phase["id"] > seen:
                    typer.echo(phase["text"])
                    seen = phase["id"]
            if not current["working"]:
                break
            time.sleep(POLL_S)
    except KeyboardInterrupt:
        typer.echo(DETACHED)
        return
    run = current["run"]
    if run is not None and run["status"] in ("blocked", "cancelled"):
        raise typer.Exit(code=1)


def _control(project: str, action: str, run_id: int | None) -> str:
    """``/run/<action>``, for the given run or else the project's current one."""
    query = f"?run_id={run_id}" if run_id is not None else ""
    return f"{_base(project)}/run/{action}{query}"


@run_app.command("next")
def next_command(
    project: ProjectArg,
    ticket: Annotated[
        str | None, typer.Argument(metavar="[TICKET]", help="A ready ticket to run instead.")
    ] = None,
) -> None:
    """Run the next ready ticket (or TICKET) and follow it."""
    path = f"/run/ticket/{ticket}" if ticket is not None else "/run/next"
    _call("POST", f"{_base(project)}{path}")
    _follow(project)


@run_app.command("all")
def all_command(project: ProjectArg) -> None:
    """Run ready tickets one after another until one doesn't finish; follow them."""
    _call("POST", f"{_base(project)}/run/all")
    _follow(project)


@run_app.command("pause")
def pause_command(project: ProjectArg, run_id: RunOption = None) -> None:
    """Pause the run after its current step."""
    run = _call("POST", _control(project, "pause", run_id))
    typer.echo(f"run {run['id']} ({run['ticket_id']}) pauses after its current step")


@run_app.command("resume")
def resume_command(project: ProjectArg, run_id: RunOption = None) -> None:
    """Resume a paused or interrupted run now, and follow it."""
    _call("POST", _control(project, "resume", run_id))
    _follow(project)


@run_app.command("cancel")
def cancel_command(project: ProjectArg, run_id: RunOption = None) -> None:
    """Cancel the run: stop the agent, remove its worktree, ticket back to ready. Finished
    attempts stay in git (`spool run kept`); work that isn't committed is lost."""
    run = _call("POST", _control(project, "cancel", run_id))
    typer.echo(f"cancelling run {run['id']} ({run['ticket_id']})")


TicketArg = Annotated[str, typer.Argument(metavar="TICKET", help="Ticket id, like T04.")]


@run_app.command("approve")
@run_app.command("integrate")
def approve_command(project: ProjectArg, ticket: TicketArg) -> None:
    """Merge a ticket waiting for your approval (or for integration), and follow it."""
    _call("POST", f"{_base(project)}/tickets/{ticket}/approve")
    _follow(project)


@run_app.command("reject")
def reject_command(
    project: ProjectArg,
    ticket: TicketArg,
    note: Annotated[str, typer.Option("--note", help="What should change.")] = "",
) -> None:
    """Send a waiting ticket back to the agent with your note, and follow it."""
    if not note.strip():
        fail("error: say what should change with --note")
    _call("POST", f"{_base(project)}/tickets/{ticket}/reject", {"note": note})
    _follow(project)


class After(StrEnum):
    """What follows the unblocked tickets."""

    RUN_ALL = "run-all"
    STOP = "stop"


@run_app.command("unblock")
def unblock_command(
    project: ProjectArg,
    tickets: Annotated[list[str], typer.Argument(metavar="TICKET...", help="Blocked ticket ids.")],
    note: Annotated[str, typer.Option("--note", help="What the agent should do.")] = "",
    reset_retries: Annotated[
        bool, typer.Option(help="Give each run its full retries again.")
    ] = True,
    then: Annotated[
        After | None,
        typer.Option(help="What follows. Default: stop for one ticket, run-all for several."),
    ] = None,
) -> None:
    """Go on with blocked tickets, all with the same note, and follow them."""
    if not note.strip():
        fail("error: say what should change with --note")
    body: dict[str, Any] = {"note": note, "reset_retries": reset_retries}
    if len(tickets) == 1 and then is None:
        _call("POST", f"{_base(project)}/tickets/{tickets[0]}/unblock", body)
    else:
        after = "stop" if then is After.STOP else "run_all"
        _call("POST", f"{_base(project)}/run/unblock", {**body, "tickets": tickets, "then": after})
    _follow(project)


def policy_line(run: dict[str, Any]) -> str:
    """The run's merge-policy hits (``needs you: …``), or ``""``."""
    policy = run.get("policy")
    return str(policy["summary"]) if policy else ""


@run_app.command("discard")
def discard_command(project: ProjectArg, ticket: TicketArg) -> None:
    """Remove an interrupted or blocked ticket's worktree and set it back to ready. Finished
    attempts stay in git (`spool run kept`); work that isn't committed is lost."""
    _call("POST", f"{_base(project)}/tickets/{ticket}/discard")
    typer.echo(f"{ticket} discarded; it is ready again")


@run_app.command("follow-ups")
def follow_ups_command(project: ProjectArg) -> None:
    """List the edge cases the reviews of merged tickets found and let through."""
    found = _call("GET", f"{_base(project)}/follow-ups")["items"]
    if not found:
        typer.echo(f"no follow-ups in '{project}'")
    for one in found:
        against = one["against"]
        places = f"{one['file']}:{one['location']} and {against['file']}:{against['location']}"
        typer.echo(f"{one['ticket_id']} · {one['kind']} [{places}]")
        for label in ("problem", "when", "fix"):
            if one[label]:  # untrusted text, on one line
                typer.echo(f"  {label}: {' '.join(one[label].split())}")


@run_app.command("kept")
def kept_command(project: ProjectArg) -> None:
    """List the finished attempts of cancelled and discarded tickets, with the command that
    makes a branch of each."""
    found = _call("GET", f"{_base(project)}/run/kept")["items"]
    if not found:
        typer.echo(f"no kept work in '{project}'")
    for one in found:
        commits = "1 commit" if one["commits"] == 1 else f"{one['commits']} commits"
        typer.echo(
            f"{one['ticket_id']} · run {one['run_id']} · {one['how']} {one['kept_at']}"
            f" · {commits} ({one['commit'][:7]})"
        )
        typer.echo(f"  git switch -c <name> {one['ref']}")


@run_app.command("status")
def status_command(project: ProjectArg) -> None:
    """Show the project's active run, or else the last ticket merged."""
    current = _call("GET", f"{_base(project)}/runs/current")
    run = current["run"]
    if not current["active"] or run is None:
        typer.echo(f"no active run in '{project}'")
        if run is not None and run.get("pr_number") is not None:
            typer.echo(
                f"{run['ticket_id']} · {run['status']} · PR #{run['pr_number']} · {run['pr_url']}"
            )
        if run is not None and run["status"] == "awaiting_approval" and policy_line(run):
            typer.echo(f"{run['ticket_id']} · {run['status']} · {policy_line(run)}")
        merged = current.get("last_merged")
        if merged is not None:
            sha = merged["commit"][:SHORT_SHA]
            typer.echo(f"last merged: {merged['ticket_id']} · {sha} · {merged['tag']}")
        return
    tokens = current["input_tokens"] + current["output_tokens"]
    typer.echo(
        f"run {run['id']} · {run['ticket_id']} · {run['status']} · "
        f"{current['attempts']} attempts · {tokens:,} tokens"
    )
    if run.get("pr_number") is not None:
        typer.echo(f"PR #{run['pr_number']} · {run['pr_url']}")
    if policy_line(run):
        typer.echo(policy_line(run))
    if current["phases"]:
        typer.echo(current["phases"][-1]["text"])
