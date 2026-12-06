"""`spool endpoints` lists the custom OpenAI-compatible endpoints defined on this machine;
`spool endpoints test <name>` runs the same two probes as the app's Test button and keeps
the result on the endpoint. Local, like `spool agents`: the daemon need not run. Exits 1
when a probe fails.
"""

from typing import Annotated

import typer

from spoolhq.cli.common import fail
from spoolhq.core.config import ensure_home
from spoolhq.services.endpoints import (
    Endpoint,
    EndpointError,
    LastTest,
    ProbeResult,
    get_endpoint,
    list_endpoints,
    record_test,
)
from spoolhq.services.endpoints.probe import probe_endpoint
from spoolhq.services.secrets import read_endpoint_key

endpoints_app = typer.Typer(
    name="endpoints",
    help="Custom OpenAI-compatible endpoints defined on this machine.",
    invoke_without_command=True,
)


def _word(probe: ProbeResult) -> str:
    return "passed" if probe.passed else "failed"


def describe_test(test: LastTest | None) -> str:
    if test is None:
        return "  last test  never"
    at = test.at.strftime("%Y-%m-%d %H:%M UTC")
    found, tools = _word(test.reachable), _word(test.calls_tools)
    return f"  last test  {at} · reachable {found} · calls tools {tools}"


def describe(endpoint: Endpoint) -> list[str]:
    label = f" ({endpoint.label})" if endpoint.label else ""
    return [
        f"{endpoint.name}{label}",
        f"  base url   {endpoint.base_url}",
        f"  wire api   {endpoint.wire_api}",
        describe_test(endpoint.last_test),
    ]


@endpoints_app.callback()
def list_command(ctx: typer.Context) -> None:
    """List the endpoints, with label, wire API and last test result."""
    if ctx.invoked_subcommand is not None:
        return
    try:
        endpoints = list_endpoints(ensure_home())
    except EndpointError as exc:
        fail(f"error: {exc}")
    if not endpoints:
        typer.echo("No endpoints defined. Add one in the app: Settings, Agents, Endpoints.")
    for endpoint in endpoints:
        typer.echo("\n".join(describe(endpoint)))


@endpoints_app.command("test")
def test_command(
    name: Annotated[str, typer.Argument(help="The endpoint's name.")],
    model: Annotated[
        str | None, typer.Option(help="Model for the tool probe; default: the first listed.")
    ] = None,
) -> None:
    """Run the Reachable and Calls tools probes against an endpoint."""
    home = ensure_home()
    try:
        endpoint = get_endpoint(home, name)
        result = probe_endpoint(endpoint, read_endpoint_key(name), model)
        record_test(home, endpoint, result)
    except EndpointError as exc:
        fail(f"error: {exc}")
    for title, probe in (("Reachable", result.reachable), ("Calls tools", result.calls_tools)):
        typer.echo(f"{title:<12} {_word(probe):<7} {probe.message}")
    if result.models:
        typer.echo(f"Models       {', '.join(result.models)}")
    if not (result.reachable.passed and result.calls_tools.passed):
        raise typer.Exit(1)
