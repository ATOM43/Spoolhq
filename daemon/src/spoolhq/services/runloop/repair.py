"""The one repair SpoolHQ makes in code (T71): run the project's declared ``format``
command on an attempt whose first failure is the format gate.

The command comes from ``project.yaml`` only, never from gate output or ticket text,
and must equal one of the project's declared commands token for token (as the
acceptance gate matches a ticket's commands; never a prefix). It runs like a gate:
argument list, no shell, the gates' scrubbed environment, the lint gate's timeout.
"""

from typing import Any

from spoolhq.services.gates import exact_command, try_command
from spoolhq.services.git import run_git
from spoolhq.services.runloop.gitlink import sweep
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runs import Attempt, append_transcript

DEFAULT_TIMEOUT_S = 300.0


def _changed(ctx: RunContext) -> list[str]:
    out = run_git(("status", "--porcelain", "-z"), ctx.worktree.path).check().stdout
    return sorted({entry[3:] for entry in out.split("\0") if len(entry) > 3})


def run_format(ctx: RunContext, attempt: Attempt, gate_ran: bool) -> dict[str, Any] | None:
    """Run ``commands.format`` once in the worktree; the repair's record (``command``,
    ``status``, ``files`` it changed, ``refused`` if it may not run), or None when the
    project declares no format command. ``gate_ran``: the format gate already ran it
    (no ``format_check``), so that run is the repair and it doesn't run again. The
    caller commits and re-runs the gates."""
    requested = ctx.project.commands.format
    if not requested:
        return None
    argv = exact_command(requested, ctx.project.commands.model_dump())
    record: dict[str, Any]
    if isinstance(argv, str):
        record = {"command": requested, "status": "refused", "refused": argv}
    elif gate_ran:
        record = {"command": requested, "status": "passed", "files": _changed(ctx)}
    else:
        timeout = ctx.project.gates.command_timeouts().get("lint", DEFAULT_TIMEOUT_S)
        result = try_command(
            "format",
            requested,
            ctx.worktree.path,
            timeout,
            ctx.flags.cancel,
            sandbox=ctx.sandbox,
        )
        sweep(ctx)
        record = {"command": requested, "status": result.status.value, "files": _changed(ctx)}
    append_transcript(attempt, {"type": "spoolhq_repair", **record})
    return record
