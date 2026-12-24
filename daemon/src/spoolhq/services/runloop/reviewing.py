"""What a run hands its reviewer: the ticket, the committed change, what the gates said, the
spec and the product around it. Never the implementer's account of its work (139)."""

from spoolhq.services.gates import GateRun, gate_checked
from spoolhq.services.projects import spec_text
from spoolhq.services.review import GateLine, ReviewInputs
from spoolhq.services.runloop.acceptance import review_cases
from spoolhq.services.runloop.guards import merge_base, reviewed_change
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.product import product_view
from spoolhq.services.runloop.prompting import code_map
from spoolhq.services.runloop.quality import offered_report


def review_inputs(ctx: RunContext, gate_run: GateRun) -> ReviewInputs:
    items = [(item.text, item.check) for item in ctx.ticket.done_when]
    found = review_cases(ctx.worktree.path, ctx.project, ctx.ticket)
    diff, files = reviewed_change(ctx)
    return ReviewInputs(
        ticket_id=ctx.ticket_id,
        title=ctx.ticket.meta.title,
        body=ctx.ticket.body,
        done_when=tuple(text for text, _ in items),
        gate_checked=gate_checked(items, ctx.project.commands.model_dump(), gate_run, *found),
        diff=diff,
        changed_files=files,
        gate_summary=tuple(GateLine(r.name, r.command, r.status.value) for r in gate_run.results),
        worktree=ctx.worktree.path,
        notes_home=ctx.notes_home,
        coverage_report=offered_report(ctx, files),
        spec=spec_text(ctx.project.name, projects_dir=ctx.projects_dir),
        product=product_view(
            ctx.project,
            ctx.projects_dir,
            ctx.worktree.path,
            base=merge_base(ctx),
            changed=files,
            home=ctx.notes_home,
            code_map=code_map(ctx),
        ),
    )
