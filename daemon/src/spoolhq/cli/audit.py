"""`spool audit`: what is wrong with a project's code, and what the user decides about it. The
daemon does the work, so it must be running."""

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import typer

from spoolhq.cli.client import ApiClient, ApiError
from spoolhq.cli.common import fail, settings

audit_app = typer.Typer(
    name="audit",
    help="Find what is wrong with a project's code. Nothing in the repository changes.",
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
    "read": "an agent reads the worst files (this takes some minutes)",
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
    kind = f"[{item['kind']}, {item['severity']}] " if item["severity"] else ""
    lines = [f"  {item['id']}  {mark}{kind}{_place(item)}{item['text']}"]
    lines += [f"      also {_place(place)}{place['quote']}" for place in item["places"]]
    if item["cycle"]:
        lines.append(f"      {' → '.join([*item['cycle'], item['cycle'][0]])}")
    return lines


def _target(view: dict[str, Any]) -> list[str]:
    """The structure to aim for, as the user has it or as the agent proposes it."""
    proposed = view["report"]["target"]
    choice = view["choice"] or {"target": None, "confirmed": False}
    target = choice["target"] or proposed
    if target is None:
        return []
    state = "confirmed" if choice["confirmed"] else "proposed"
    if choice["target"] and not choice["confirmed"]:
        state = "yours, not confirmed"
    lines = ["", f"Structure to aim for ({state})"]
    if target["keep"]:
        lines.append("  The structure that is there stays.")
    lines.append(f"  {(proposed if choice['confirmed'] and proposed else target)['summary']}")
    lines += [f"  {folder['path']}: {folder['what']}" for folder in target["folders"]]
    return lines + [f"  - {rule}" for rule in target["rules"]]


def report_lines(view: dict[str, Any], show_all: bool) -> list[str]:
    report, comparison = view["report"], view["comparison"]
    numbers: dict[str, dict[str, Any]] = {}
    for change in comparison["numbers"] if comparison else ():
        numbers.setdefault(change["part"], {})[change["name"]] = change["before"]
    lines = [f"Audit {report['number']} of commit {report['commit'][:10]}"]
    lines += [f"What bothers you: {report['wish']}"] if report["wish"] else []
    lines += [_part(part, numbers.get(part["name"], {})) for part in report["parts"]]
    ids = set(view["choice"]["leave_out"]) if view["choice"] else set()
    found = [item for item in report["findings"] if item["id"] not in ids]
    apart = [item for item in report["findings"] if item["id"] in ids]
    left_out = {kind: len(ids) for kind, ids in report["left_out"].items()}
    total = len(found) + sum(left_out.values())
    lines += ["", f"{total} findings, worst first" if total else "No findings"]
    new = set(comparison["new"]) - ids if comparison else set()
    shown = found if show_all else found[:SHOWN]
    for item in shown:
        lines += _finding(item, "new  " if item["id"] in new else "")
    if more := len(found) - len(shown):
        lines.append(f"  and {more} more: spool audit show --all")
    lines += [f"  and {count} more of the kind {kind}" for kind, count in left_out.items()]
    lines += _target(view)
    if apart:
        lines += ["", f"Left out by you: {len(apart)} (back with --undo)"]
        lines += [line for item in apart for line in _finding(item, "")]
    if view["choice_error"]:
        lines += ["", view["choice_error"]]
    if comparison:
        # Left out is left out, whoever looked at it again.
        comparison = {
            **comparison,
            "left": [key for key in comparison["left"] if key not in ids],
            "not_looked_at": [i for i in comparison["not_looked_at"] if i["id"] not in ids],
        }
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
def run_command(
    project: ProjectArg,
    wish: Annotated[
        str | None, typer.Option("--wish", help="What bothers you; the agent looks there first.")
    ] = None,
    measure_only: Annotated[
        bool, typer.Option("--measure-only", help="Only measure; no agent reads the code.")
    ] = False,
) -> None:
    """Look at the last commit of the default branch in a copy: run the project's commands, then
    let the planner's agent read the worst files. Exits with 0 when it finished, whatever it
    found. Ctrl+C cancels."""
    base = f"/api/projects/{project}/audit"
    told, started = 0, False
    try:
        with ApiClient.from_settings(settings(), timeout=TIMEOUT_S) as client:
            try:
                job = client.post(base, {"wish": wish, "measure_only": measure_only})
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
        typer.echo(
            json.dumps({key: view[key] for key in ("report", "comparison", "choice")}, indent=2)
        )
    elif view["report"] is None:
        fail(f"'{project}' has no audit yet: spool audit run {project}")
    else:
        typer.echo("\n".join(report_lines(view, show_all)))


def _change(project: str, change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    """Let ``change`` edit what the user decided, and keep it."""
    base = f"/api/projects/{project}/audit"
    try:
        with ApiClient.from_settings(settings()) as client:
            view, etag = client.get_with_etag(base)
            if view["choice"] is None:
                fail(f"error: {view['choice_error']}")
            change(view["choice"])
            choice: dict[str, Any] = client.put(f"{base}/choice", view["choice"], etag)
    except ApiError as exc:
        fail(f"error: {exc}")
    return choice


@audit_app.command("leave-out")
def leave_out_command(
    project: ProjectArg,
    ids: Annotated[list[str], typer.Argument(help="The findings' ids, as `show` has them.")],
    undo: Annotated[bool, typer.Option("--undo", help="Take them back.")] = False,
) -> None:
    """Leave findings out, in later audits too."""

    def change(choice: dict[str, Any]) -> None:
        kept = [key for key in choice["leave_out"] if key not in ids]
        choice["leave_out"] = kept if undo else [*kept, *ids]

    choice = _change(project, change)
    typer.echo(f"{len(choice['leave_out'])} left out")


@audit_app.command("target")
def target_command(
    project: ProjectArg,
    file: Annotated[
        str | None, typer.Option("--file", help="Take the structure from this JSON file, or -.")
    ] = None,
    confirm: Annotated[bool, typer.Option("--confirm", help="Later audits keep to it.")] = False,
    reopen: Annotated[bool, typer.Option("--reopen", help="The next audit proposes one.")] = False,
) -> None:
    """Print the structure to aim for as JSON, change it, confirm it or open it again."""
    if confirm and reopen:
        fail("error: use --confirm or --reopen, not both")
    if file is None and not confirm and not reopen:
        try:
            with ApiClient.from_settings(settings()) as client:
                view = client.get(f"/api/projects/{project}/audit")
        except ApiError as exc:
            fail(f"error: {exc}")
        target = (view["choice"] or {}).get("target") or (view["report"] or {}).get("target")
        if target is None:
            fail(f"No audit proposed a structure for '{project}' yet")
        typer.echo(json.dumps(target, indent=2, ensure_ascii=False))
        return
    given = None
    if file is not None:
        try:
            data = sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8")
            given = json.loads(data)
        except (OSError, ValueError) as exc:
            fail(f"error: can't read the structure: {exc}")

    def change(choice: dict[str, Any]) -> None:
        choice["target"] = given if file is not None else choice["target"]
        choice["confirmed"] = confirm or (choice["confirmed"] and not reopen)

    choice = _change(project, change)
    typer.echo("The structure is confirmed" if choice["confirmed"] else "The structure is open")
