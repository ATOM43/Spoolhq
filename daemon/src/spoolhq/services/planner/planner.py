"""``generate_plan()``: one read-only agent run that turns a project's spec into drafts.

The agent runs in the project's repository, or in a copy with the chosen template already in
it (``stack.planner_files``), with Read, Glob and Grep only. Its
``<plan>`` block is validated in code; invalid output is retried once with the errors
(never the previous output), and a second invalid answer fails with nothing written,
unless all that is wrong is items' checks: then the plan is written with those items as
they are, and approval stays blocked until the user fixes them. A screen of the UI spec
that no ticket builds, an ``allow_deletions`` entry that matches no file, an item that
names a command nobody runs, and what the comparison with the task finds (``task_checks``)
are asked about once too, but never cost a plan that is fine otherwise.
"""

import dataclasses
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spoolhq.core.ids import brief_kind
from spoolhq.core.tokens import weighted_tokens
from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    Budget,
    Outcome,
    RunResult,
    reads_with_shell,
    repo_settings_refusal,
)
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.notes import FolderFiles, notes_home
from spoolhq.services.planner.checks import declared_gates
from spoolhq.services.planner.commands import declared_commands
from spoolhq.services.planner.evidence import collect_evidence, sample_data
from spoolhq.services.planner.features import feature_task
from spoolhq.services.planner.model import InvalidPlan, PlannerError, PlanResult
from spoolhq.services.planner.prompt import render_planner_prompt, ui_spec_block
from spoolhq.services.planner.setup import describe_stack
from spoolhq.services.planner.store import (
    Existing,
    Written,
    load_existing,
    rename_ids,
    waiting_stack,
    write_plan,
)
from spoolhq.services.planner.task_checks import Task
from spoolhq.services.planner.task_parts import split_task
from spoolhq.services.planner.ui_images import described_images
from spoolhq.services.planner.ui_present import UiWork, own_ids, present_ui
from spoolhq.services.planner.ui_spec import design_policy
from spoolhq.services.planner.validate import CheckedPlan, check_plan, parse_plan
from spoolhq.services.projects import (
    NO_TEST_COMMAND,
    Project,
    ProjectError,
    SpecNotConfirmed,
    check_plannable,
    load_project,
    plan_in,
    run_data_dir,
    settings_to_run,
)
from spoolhq.services.projects import template_description as stored_description
from spoolhq.services.stack import PlannedStack, added_files, code_scope, planner_files
from spoolhq.services.tickets import EXPECTED
from spoolhq.services.uispec import UiSpec, narrowed, parse_ui_spec, screen_file

PLANNER_MAX_TURNS = 30
SPEC_FILE = "CONTEXT.md"
PROMPTS_DIR = "prompts"


def _ignore(_event: AgentEvent) -> None:
    pass


def _no_retry() -> None:
    pass


def read_spec(workspace: Path) -> str:
    try:
        return plan_in(workspace).spec_text()
    except SpecNotConfirmed as exc:
        raise PlannerError(str(exc)) from exc
    except FileNotFoundError:
        raise PlannerError(f"no {SPEC_FILE} in {workspace}: write the spec there first") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise PlannerError(f"cannot read {SPEC_FILE}: {exc}") from exc


def _kept_setup(project: str, projects_dir: Path, existing: Existing) -> str | None:
    """The last plan's setup ticket for the same new stack, if the user edited it: it stays,
    so the new plan gets no second one."""
    settings = load_project(project, projects_dir=projects_dir)
    waiting = waiting_stack(settings, run_data_dir(project, projects_dir))
    kept = {ticket.id for ticket in existing.kept}
    return waiting.setup if waiting and waiting.setup in kept else None


def _approved_screens(settings: Project) -> UiSpec | None:
    """The approved UI spec for a bug's plan, in which nothing is to be built; without the
    screens whose file can't be used. None without a screen."""
    present = present_ui(settings)
    if present.spec is None or present.spec.no_ui is not None:
        return None
    spec = narrowed(present.spec, (), shell=False)
    usable = tuple(s for s in spec.screens if screen_file(s.id) not in present.wrong)
    return dataclasses.replace(spec, screens=usable) if usable else None


def generate_plan(
    project: str,
    runner: AgentRunner,
    *,
    projects_dir: Path,
    home: Path,
    template_description: str | None = None,
    model: str | None = None,
    on_raw: RawCallback | None = None,
    on_event: EventCallback = _ignore,
    on_retry: Callable[[], None] = _no_retry,
    cancel: threading.Event,
    code_map: str | None = None,
    ui_spec: str | None = None,
    ui_work: UiWork | None = None,
    stack: PlannedStack | None = None,
    feature: str | None = None,
) -> PlanResult:
    """Plan ``project`` from its ``CONTEXT.md``, or only its ``feature``, which may be a bug, from
    that one's brief, and write the drafts.

    ``home`` is the SpoolHQ home (denied to the agent). Without ``template_description``
    the workspace's ``TEMPLATE.md`` is used, if there is one. ``code_map`` is the code
    graph's summary, cut to ``context.code_map_chars``; the evidence inventory
    (``collect_evidence``) is cut to ``context.evidence_chars``. ``ui_spec`` is the checked
    UI spec the plan must follow, None without a UI, and ``ui_work`` a feature's part of it: only
    that has work for a ticket. With a ``stack`` that approval will
    apply, its settings and description count instead of the project's; a new stack's first
    ticket must set the project up. ``on_retry`` is
    called before an invalid answer is asked again. The tickets are written against what is
    there then (``write_plan``); a ``cancel`` set by then writes nothing. Raises PlannerError
    before the agent starts (bad project, invalid ticket files, no spec), StackError when the
    template can't go into the repository, and whatever
    ``runner.run`` raises then; everything after the agent started is in the result.
    """
    planned = feature_task(project, feature, projects_dir=projects_dir) if feature else None
    try:
        settings = stack.settings if stack else settings_to_run(project, projects_dir=projects_dir)
        if template_description is None and stack is not None:
            template_description = stack.description
        if template_description is None:
            # The description saved by `spool init --template` (TEMPLATE.md).
            template_description = stored_description(project, projects_dir=projects_dir)
        if planned is None:
            check_plannable(project, projects_dir=projects_dir)
    except ProjectError as exc:
        raise PlannerError(str(exc)) from exc
    workspace = run_data_dir(project, projects_dir)
    spec = planned.brief.task if planned else read_spec(workspace)
    product = planned.product if planned else None
    existing = load_existing(project, projects_dir=projects_dir, feature=feature)
    test_command = settings.commands.test
    if test_command is None:
        raise PlannerError(NO_TEST_COMMAND)
    policy = AgentPolicy.read_only_for(settings.repo_path, home, role="planner")
    if refused := repo_settings_refusal(runner, settings.repo_path):
        raise PlannerError(refused)
    bug = feature is not None and brief_kind(feature) == "bug"
    image_notes: list[dict[str, str]] = []
    if bug:
        policy, found = design_policy(settings, home, feature=feature)
        image_notes = described_images(settings, workspace, found.images)
    evidence = collect_evidence(settings, spec)
    context = settings.context
    # Counted against the context budget: what the specs and code map leave, at most the cap.
    used = (
        len(spec)
        + len(product or "")
        + (min(len(code_map), context.code_map_chars) if code_map else 0)
    )
    used += len(ui_spec_block(ui_spec, ui_work)["text"] or "") if ui_spec else 0
    evidence_chars = max(0, min(context.evidence_chars, context.max_chars - used))
    shown = sample_data(settings, spec).files if evidence_chars else {}
    task = Task(
        spec, split_task(spec), shown, context.max_ticket_lines, first=EXPECTED if bug else ""
    )
    limit = settings.agents.budget_per_ticket
    results: list[RunResult] = []
    errors: list[str] = []

    def finish(
        error: str | None,
        written: Written | None = None,
        rejected: tuple[str, ...] = (),
        fixed: tuple[str, ...] = (),
    ) -> PlanResult:
        costs = [r.cost_micro_usd for r in results if r.cost_micro_usd is not None]
        return PlanResult(
            # A plan can be written although the run that asked for its screens didn't end well.
            outcome=Outcome.COMPLETED if written else results[-1].outcome,
            error=error,
            written=written.ids if written else (),
            deleted=written.deleted if written else (),
            kept=written.kept if written else tuple(ticket.id for ticket in existing.kept),
            rejected=rejected,
            attempts=len(results),
            input_tokens=sum(r.input_tokens for r in results),
            output_tokens=sum(r.output_tokens for r in results),
            cache_read_tokens=sum(r.cache_read_tokens for r in results),
            cost_micro_usd=sum(costs) if costs else None,
            renumbered=tuple(
                f"{old} is now {new}: the number was taken while planning"
                for old, new in (written.renamed.items() if written else ())
            ),
            fixed=fixed,
        )

    def write(checked: CheckedPlan) -> PlanResult:
        written = write_plan(
            project,
            checked.drafts,
            projects_dir=projects_dir,
            cancel=cancel,
            choice=stack.choice if stack else None,
            setup=checked.setup,
            ui_spec=spec_parts is not None,
            ui_work=ui_work,
            unmatched=checked.unmatched,
            template_files=added,
            notes=checked.notes,
            brief=planned.brief if planned else None,
        )
        if written is None:
            cancelled = finish("planner run ended: cancelled")
            return dataclasses.replace(cancelled, outcome=Outcome.CANCELLED)
        rejected, fixed = (
            tuple(rename_ids(line, written.renamed) for line in lines)
            for lines in (checked.rejected, checked.fixed)
        )
        return finish(None, written, rejected, fixed)

    final: list[str] = []

    def capture(message: dict[str, Any]) -> None:
        # The result's full final text; RunResult.summary keeps only its end.
        if message.get("type") == "result" and isinstance(message.get("result"), str):
            final.append(message["result"])
        if on_raw is not None:
            on_raw(message)

    new_stack = stack.choice.stack if stack else None
    code = stack.choice.code if stack else None
    kept_setup = _kept_setup(project, projects_dir, existing) if new_stack else None
    gates, notes = declared_gates(settings), notes_home(FolderFiles(settings.repo_path))
    spec_parts = parse_ui_spec(ui_spec, reachable=own_ids(ui_work)).spec if ui_spec else None
    if spec_parts and ui_work:
        spec_parts = ui_work.narrow(spec_parts)
    screens = _approved_screens(settings) if bug and context.ui_spec else None
    commands = declared_commands(settings.commands)
    usable: CheckedPlan | None = None  # the first answer, when it only has things to ask about
    with planner_files(settings, stack) as files:
        if files.folder != settings.repo_path:
            policy = AgentPolicy.read_only_for(files.folder, home, role="planner")
            if refused := repo_settings_refusal(runner, files.folder):
                raise PlannerError(refused)
        added = added_files(files, settings.repo_path)
        for attempt in range(2):
            left = None
            if limit is not None and limit.tokens is not None:
                used = sum(
                    weighted_tokens(r.input_tokens, r.output_tokens, r.cache_read_tokens)
                    for r in results
                )
                if used >= limit.tokens:
                    if usable:
                        return write(usable)
                    return finish(f"budget used up: {used:,} of {limit.tokens:,} weighted tokens")
                left = limit.tokens - used
            if attempt > 0:
                on_retry()
            final.clear()
            prompt = render_planner_prompt(
                spec,
                existing,
                test_command,
                template_description=template_description,
                previous_errors=errors or None,
                override_dir=workspace / PROMPTS_DIR,
                code_map=code_map,
                code_map_chars=settings.context.code_map_chars,
                evidence=evidence,
                evidence_chars=evidence_chars,
                gates=gates,
                commands=commands,
                shell_reads=reads_with_shell(runner.name),
                home=notes,
                ui_spec=ui_spec,
                ui_work=ui_work,
                template_pending=stack is not None and code is None,
                new_stack=describe_stack(stack) if stack and new_stack else None,
                existing_code=code is not None,
                setup_ticket=kept_setup,
                added_scope=code_scope(new_stack, code)
                if new_stack and code and not kept_setup
                else (),
                parts=task.parts,
                product=product,
                bug=bug,
                screens=screens.screens if screens else (),
                has_images=bool(policy.images),
                image_notes=image_notes,
                max_ticket_lines=context.max_ticket_lines,
            )
            result = runner.run(
                prompt,
                policy,
                Budget(max_turns=PLANNER_MAX_TURNS, max_usd=None, max_tokens=left),
                model=model,
                on_event=on_event,
                on_raw=capture,
                cancel=cancel,
            )
            results.append(result)
            if result.outcome is not Outcome.COMPLETED:
                if usable and result.outcome is not Outcome.CANCELLED:
                    return write(usable)
                detail = f": {result.error}" if result.error else ""
                return finish(f"planner run ended: {result.outcome.value}{detail}")
            try:
                checked = check_plan(
                    parse_plan(final[-1] if final else result.summary),
                    existing,
                    test_command,
                    gates=gates,
                    home=notes,
                    new_stack=new_stack,
                    code=code,
                    kept_setup=kept_setup,
                    ui_spec=screens or spec_parts,
                    files=files.names,
                    commands=commands,
                    task=task,
                    feature=feature,
                )
            except InvalidPlan as exc:
                if usable:
                    return write(usable)
                errors = exc.errors
                continue
            if attempt == 0 and (checked.rejected or checked.asked):
                errors = [*checked.rejected, *checked.asked]
                usable = None if checked.rejected else checked
                continue
            # Items to fix by hand are worse than a warning, and so are more warnings.
            worse = usable is not None and (checked.rejected or checked.left > usable.left)
            return write(usable if usable and worse else checked)

        return finish("planner output invalid: " + "; ".join(errors))
