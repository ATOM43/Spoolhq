"""`spool audit run|show`: measure what is wrong with a project's code. The daemon does the
work, so it must be running."""

import json
import time
from typing import Annotated, Any

import typer

from spoolhq.cli.client import ApiClient, ApiError
from spoolhq.cli.common import fail, settings

audit_app = typer.Typer(
    name="audit",
    help="Measure what is wrong with a project's code. Nothing in the repository changes.",
    no_args_is_help=True,
)

ProjectArg = Annotated[str, typer.Argument(help="Project name.")]
POLL_S = 0.5
TIMEOUT_S = 30.0
"""A cancel waits until the copy is removed."""
SHOWN = 30
STEPS = {
    "files": "counting files and lines",
    "secrets": "looking for secrets in the code",
    "cycles": "looking for import cycles",
    "install": "running the install command",
    "lint": "running the lint command",
    "tests": "running the tests",
    "coverage": "reading the coverage",
}
STATES = {"not_measured": "not measured", "failed": "failed"}


def _number(value: float | None) -> str:
    return "–" if value is None else f"{value:,}"


def _part(part: dict[str, Any], before: dict[str, Any]) -> str:
    """One part's line: its numbers, each with the one before where it changed."""
    if part["state"] != "measured":
        return f"  {part['name']:<9} {STATES[part['state']]}: {part['reason']}"
    told = []
    for name, value in part["numbers"].items():
        was = before.get(name, value)
        told.append(f"{name.replace('_', ' ')} {_number(value)}")
        if was != value:
            told[-1] += f" (before {_number(was)})"
    why = f"; {part['reason']}" if part["reason"] else ""
    return f"  {part['name']:<9} {', '.join(told) or 'nothing to count'}{why} [{part['seconds']} s]"


def _place(item: dict[str, Any]) -> str:
    if item["file"] is None:
        return ""
    return f"{item['file']}{':' + str(item['line']) if item['line'] else ''}: "


def _finding(item: dict[str, Any], mark: str) -> list[str]:
    lines = [f"  {mark}{_place(item)}{item['text']}"]
    if item["cycle"]:
        lines.append(f"      {' → '.join([*item['cycle'], item['cycle'][0]])}")
    return lines


def report_lines(view: dict[str, Any], show_all: bool) -> list[str]:
    report, comparison = view["report"], view["comparison"]
    numbers: dict[str, dict[str, Any]] = {}
    for change in comparison["numbers"] if comparison else ():
        numbers.setdefault(change["part"], {})[change["name"]] = change["before"]
    lines = [f"Audit {report['number']} of commit {report['commit'][:10]}"]
    lines += [_part(part, numbers.get(part["name"], {})) for part in report["parts"]]
    found = report["findings"]
    left_out = {kind: len(ids) for kind, ids in report["left_out"].items()}
    total = len(found) + sum(left_out.values())
    lines += ["", f"{total} findings, worst first" if total else "No findings"]
    new = set(comparison["new"]) if comparison else set()
    shown = found if show_all else found[:SHOWN]
    for item in shown:
        lines += _finding(item, "new  " if item["id"] in new else "")
    if more := len(found) - len(shown):
        lines.append(f"  and {more} more: spool audit show --all")
    lines += [f"  and {count} more of the kind {kind}" for kind, count in left_out.items()]
    if comparison:
        gone = len(comparison["gone"]) + comparison["gone_left_out"]
        lines += [
            "",
            f"Since audit {comparison['number']}: {len(new)} new, {gone} gone, "
            f"{len(comparison['left'])} left, {len(comparison['not_looked_at'])} not looked at",
        ]
        for key, word in (("gone", "gone"), ("not_looked_at", "not looked at")):
            listed = comparison[key] if show_all else comparison[key][:SHOWN]
            lines += [line for item in listed for line in _finding(item, f"{word}  ")]
            if more := len(comparison[key]) - len(listed):
                lines.append(f"  and {more} more {word}: spool audit show --all")
    return lines


def _tell(told: int, step: str) -> int:
    """Print each part up to ``step`` that wasn't told yet; how many were told by now."""
    now = list(STEPS).index(step) + 1
    for line in list(STEPS.values())[told:now]:
        typer.echo(f"{line}…", err=True)
    return max(told, now)


@audit_app.command("run")
def run_command(project: ProjectArg) -> None:
    """Measure the last commit of the default branch, and run the project's commands on a copy
    of it. Exits with 0 when it finished, whatever it found. Ctrl+C cancels."""
    base = f"/api/projects/{project}/audit"
    told, started = 0, False
    try:
        with ApiClient.from_settings(settings(), timeout=TIMEOUT_S) as client:
            try:
                job = client.post(base)
                started = True
                while job["state"] == "running":
                    told = _tell(told, job["step"])
                    time.sleep(POLL_S)
                    job = client.get(base)["job"]
            except KeyboardInterrupt:
                if started:
                    client.post(f"{base}/cancel")
                fail("cancelled")
            if job["state"] != "succeeded":
                fail(f"error: {job['error'] or 'the audit was ' + job['state']}")
            _tell(told, job["step"])
            view = client.get(base)
    except ApiError as exc:
        fail(f"error: {exc}")
    typer.echo("\n".join(report_lines(view, show_all=False)))


@audit_app.command("show")
def show_command(
    project: ProjectArg,
    show_all: Annotated[bool, typer.Option("--all", help="Show every finding.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
) -> None:
    """Show the last audit, and what changed since the one before."""
    try:
        with ApiClient.from_settings(settings()) as client:
            view = client.get(f"/api/projects/{project}/audit")
    except ApiError as exc:
        fail(f"error: {exc}")
    if as_json:
        typer.echo(json.dumps({key: view[key] for key in ("report", "comparison")}, indent=2))
    elif view["report"] is None:
        fail(f"'{project}' has no audit yet: spool audit run {project}")
    else:
        typer.echo("\n".join(report_lines(view, show_all)))
