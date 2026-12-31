"""The acceptance gate: a ticket's cases, run in its worktree (see ``acceptance.py``)."""

import os
import sys
from collections.abc import Sequence
from dataclasses import replace

from spoolhq.services.gates import (
    GATE_OK,
    SMOKE,
    Case,
    CaseError,
    GateResult,
    GateRun,
    GateStatus,
    acceptance_summary,
    case_path,
    gate_env,
    run_acceptance,
)
from spoolhq.services.planner.criteria import interface_commands
from spoolhq.services.runloop.acceptance import start_command, worktree_cases
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.withdrawals import record_withdrawn
from spoolhq.services.runs import attempt_dir

NOT_CHECKED = "not checked: {ticket} has no acceptance cases"
DECLINED = "left to the reviewer: Done when item {item}: {reason}"
WITHDRAWN = "withdrawn: {case}: {reason}"
UNANCHORED = "not checked: {ticket} carries unanchored_criteria, so no acceptance cases exist"


def acceptance_gate(ctx: RunContext, commands: GateRun) -> GateResult:
    """Run the ticket's cases in its worktree, after the command gates, and record the
    withdrawn ones the run hasn't yet (the file changed on main since). Skipped when
    install or smoke failed: the app can't be judged by its own criteria then."""
    settings, tid = ctx.project.gates, ctx.ticket_id
    statuses = {result.name: result.status for result in commands.results}
    log = attempt_dir(ctx.workspace, ctx.run_log.list_attempts(ctx.run.id)[-1]) / "acceptance.log"

    def run(cases: tuple[Case, ...], note: str, withdrawn: Sequence[str] = ()) -> GateResult:
        return run_acceptance(
            ctx.worktree.path,
            cases,
            start=start_command(ctx.project),
            allowed=list(ctx.project.commands.for_implementer().values()),
            exact=interface_commands(ctx.ticket).exact,
            env=gate_env(os.environ, platform=sys.platform),
            sandbox=ctx.sandbox,
            timeout_s=settings.acceptance.timeout_s,
            log_path=log,
            not_checked=note,
            withdrawn=withdrawn,
        )

    failed = [name for name in ("install", SMOKE) if statuses.get(name) not in (None, *GATE_OK)]
    if failed:
        return replace(run((), f"skipped: {failed[0]} failed"), status=GateStatus.SKIPPED)
    if ctx.ticket.meta.unanchored_criteria:
        return run((), UNANCHORED.format(ticket=tid))
    try:
        loaded = worktree_cases(ctx.worktree.path, ctx.project, ctx.ticket)
    except CaseError as exc:
        broken = f"{case_path(settings.acceptance_dir, tid)} is invalid: {exc}"
        return replace(run((), broken), status=GateStatus.ERROR)
    if loaded is None:
        return run((), NOT_CHECKED.format(ticket=tid))
    found, kept, withdrawn = loaded
    record_withdrawn(ctx.run_log, ctx.run.id, tid, withdrawn)
    left_out = [WITHDRAWN.format(case=w.case, reason=w.reason) for w in withdrawn]
    declined = "\n".join(DECLINED.format(item=d.item, reason=d.reason) for d in found.declined)
    if kept:  # the declined items and withdrawn cases still show in the gate's own output
        return run(kept, declined, left_out)
    if not declined and not left_out:
        return run((), NOT_CHECKED.format(ticket=tid))
    command = acceptance_summary(0, len(found.declined), len(left_out))
    return replace(run((), declined, left_out), command=command)
