"""The one repair SpoolHQ makes in code (T71): run the project's declared ``format``
command on an attempt whose only failure class is formatting.

The command comes from ``project.yaml`` only, never from gate output or ticket text,
and must equal one of the project's declared commands token for token (as the
acceptance gate matches a ticket's commands; never a prefix). It runs like a gate:
argument list, no shell, the gates' scrubbed environment, the lint gate's timeout.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from spoolhq.services.gates import command_refusal, split_command, try_command
from spoolhq.services.git import run_git
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runs import Attempt, append_transcript

DEFAULT_TIMEOUT_S = 300.0


def exact_command(requested: str, declared: Mapping[str, str | None]) -> Sequence[str] | str:
    """``requested`` as an argument list if it equals a declared command token for
    token, else why not."""
    try:
        argv = split_command(requested)
        exact = [split_command(command) for command in declared.values() if command]
    except ValueError as exc:
        return f"`{requested}` can't run: {exc}"
    return command_refusal(argv, (), exact) or argv


def _changed(ctx: RunContext) -> list[str]:
    out = run_git(("status", "--porcelain", "-z"), ctx.worktree.path).check().stdout
    return sorted({entry[3:] for entry in out.split("\0") if len(entry) > 3})


def run_format(ctx: RunContext, attempt: Attempt) -> dict[str, Any] | None:
    """Run ``commands.format`` once in the worktree; the repair's record (``command``,
    ``status``, ``files`` it changed, ``refused`` if it may not run), or None when the
    project declares no format command. The caller commits and re-runs the gates."""
    requested = ctx.project.commands.format
    if not requested:
        return None
    argv = exact_command(requested, ctx.project.commands.model_dump())
    if isinstance(argv, str):
        record: dict[str, Any] = {"command": requested, "status": "refused", "refused": argv}
    else:
        timeout = ctx.project.gates.command_timeouts().get("lint", DEFAULT_TIMEOUT_S)
        result = try_command("format", requested, ctx.worktree.path, timeout, ctx.flags.cancel)
        record = {"command": requested, "status": result.status.value, "files": _changed(ctx)}
    append_transcript(attempt, {"type": "spoolhq_repair", **record})
    return record
