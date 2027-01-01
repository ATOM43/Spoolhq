"""``ensure_ui_spec()``: the plan's UI spec before the planner starts, from the draft that
is there or from a design run (``services/planner/ui_spec.py``).

The draft is ``<workspace>/UI.md``; ``.spoolhq/ui-spec.json`` records its hash and the
hash of what it was made from. A draft that isn't as SpoolHQ wrote it is the user's: it is
checked and used, never overwritten. The table is in ``docs/planner.md``.

A feature starts from the approved spec on the default branch instead (``ui_changes.py``), and
only a draft of its own is used again. The user's changes in another one stop planning.
"""

import dataclasses
import hashlib
import json
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from spoolhq.core.ids import brief_kind
from spoolhq.services.agents import AgentRunner, Outcome
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.context import ContextError, template_text
from spoolhq.services.planner import (
    PlannerError,
    check_no_links,
    feature_task,
    keep_aside,
    load_existing,
    read_spec,
)
from spoolhq.services.planner.planner import PROMPTS_DIR
from spoolhq.services.planner.ui_changes import (
    FeatureStart,
    author_ui_changes,
    feature_start,
    still_built,
)
from spoolhq.services.planner.ui_claims import (
    RECORD_FILE,
    UI_SPEC_FILE,
    RepoFiles,
    read_record,
    recorded_changes,
    repo_files,
    route_problems,
)
from spoolhq.services.planner.ui_images import described_images
from spoolhq.services.planner.ui_present import (
    UiWork,
    own_ids,
    own_part,
    present_ui,
    read_work,
    with_edits,
)
from spoolhq.services.planner.ui_prompts import (
    UI_CHANGES_TEMPLATE,
    UI_COMMON_TEMPLATE,
    UI_SPEC_TEMPLATE,
)
from spoolhq.services.planner.ui_routes import FoundRoute, found_routes
from spoolhq.services.planner.ui_spec import (
    MAX_LISTED,
    References,
    UiSpecResult,
    author_ui_spec,
    design_policy,
    skipped_note,
)
from spoolhq.services.planner.ui_spec_view import describe_ui_spec
from spoolhq.services.projects import (
    NO_TEST_COMMAND,
    Project,
    ProjectError,
    plan_in,
    run_data_dir,
)
from spoolhq.services.projects import (
    template_description as stored_description,
)
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.scheduler import SchedulerError, ticket_files_lock
from spoolhq.services.stack import PlannedStack
from spoolhq.services.tickets import Brief, TicketError, check_same_brief
from spoolhq.services.uispec import check_references, check_sources, parse_ui_spec

BUG_KEEPS = "a bug keeps the design"


@dataclass(frozen=True)
class UiSpecStep:
    """What the planner gets, and what the user is told. All empty with ``ui_spec: false``."""

    text: str | None = None
    """The spec for the planner; None without a UI or with an ``error``."""
    error: str | None = None
    """Why planning stops here."""
    summary: str | None = None
    notes: tuple[str, ...] = ()
    path: Path | None = None
    run: UiSpecResult | None = None
    """The design run, when one was needed."""
    reused: str | None = None
    """Why the draft that was there needed no design run."""
    work: UiWork | None = None
    """For a feature: its part of ``text``."""

    @property
    def cancelled(self) -> bool:
        return self.run is not None and self.run.outcome is Outcome.CANCELLED


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path: Path) -> bytes:
    """The file's bytes; empty when it is missing or blank."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return b""
    except OSError as exc:
        raise PlannerError(f"cannot read {path}: {exc}") from exc
    return data if data.strip() else b""


def _inputs(
    settings: Project,
    task: str,
    description: str | None,
    prompt: str,
    found: References,
    files: RepoFiles,
    routes: Sequence[FoundRoute],
    notes: Sequence[Mapping[str, str]],
    product: str | None = None,
    start: FeatureStart | None = None,
) -> str:
    """The hash of what a design run is made from; of the repository's code only the UI
    files and the routes in it count. Without ``notes`` on the images it is as it was before
    there were any. ``start`` is what a feature's run starts from."""
    try:
        images = [[f, _sha256((settings.repo_path / f).read_bytes())] for f in found.images]
    except OSError as exc:
        raise PlannerError(f"cannot read a reference image: {exc}") from exc
    code = [files.ui, [[found.route, found.files] for found in routes]]
    said = [notes] if notes else []
    parts: list[object] = [
        task,
        description,
        prompt,
        images,
        *code,
        *said,
        *([product] if product else []),
    ]
    parts += start.inputs() if start else []
    return _sha256(json.dumps(parts).encode("utf-8"))


def _write(
    workspace: Path,
    result: UiSpecResult,
    text: str,
    before: bytes,
    inputs: str,
    found: References,
    routes: Sequence[str],
    work: UiWork | None,
    brief: Brief | None,
) -> None:
    """The record first, then the draft, each in one rename. A crash between them leaves
    the old draft, which ``replaces`` still recognises as SpoolHQ's own. For a feature, with
    its ``brief``, both are kept aside before that; nothing is written when it was discarded
    meanwhile."""
    record = {
        "draft": _sha256(text.encode("utf-8")),
        "replaces": _sha256(before) if before else None,
        "inputs": inputs,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "images": [note.model_dump() for note in result.images],
        "skipped": list(found.skipped),
        "changes": list(result.changes),
        "routes_without_a_screen": {r.route: r.reason for r in result.routes if r.reason},
        "routes_not_found": list(routes),
    }
    if committed := read_record(workspace).get("committed"):  # what approval wrote last
        record["committed"] = committed
    if work is not None:
        record["feature"] = work.record()
    target = workspace / RECORD_FILE
    try:
        with ticket_files_lock(workspace):
            if brief is not None:
                check_same_brief(plan_in(workspace), brief)
                keep_aside(workspace, brief.id)
            target.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(target, json.dumps(record, indent=2, ensure_ascii=False) + "\n")
            write_atomic(workspace / UI_SPEC_FILE, text)
    except (OSError, ProjectError, SchedulerError, TicketError) as exc:
        raise PlannerError(f"cannot write {UI_SPEC_FILE}: {exc}") from exc


def _prompt_text(name: str, prompts: Path) -> str:
    """The template with what it shares, unless the project has its own."""
    text = template_text(name, override_dir=prompts)
    common = template_text(UI_COMMON_TEMPLATE, override_dir=prompts)
    return text + common if UI_COMMON_TEMPLATE in text else text


def _not_mine(path: Path, planning: str | None, made_for: str | None) -> str:
    """The user's changes in the draft of another plan are never overwritten before they are
    approved."""
    return (
        f"{path} has your changes for {made_for or 'the whole product'}. Copy what you need from"
        f" it and delete it, then plan {planning or 'again'}"
    )


def _old_base(feature: str, branch: str) -> str:
    return (
        f"{UI_SPEC_FILE} has your changes for {feature}, but the UI spec on {branch} changed"
        f" since it was written. Copy your changes, delete {UI_SPEC_FILE} and plan {feature} again"
    )


def ensure_ui_spec(
    settings: Project,
    runner: AgentRunner,
    *,
    projects_dir: Path,
    home: Path,
    cancel: threading.Event,
    report: Callable[[str], None],
    template_description: str | None = None,
    code_map: str | None = None,
    on_raw: RawCallback | None = None,
    on_event: EventCallback | None = None,
    on_retry: Callable[[], None] | None = None,
    stack: PlannedStack | None = None,
    feature: str | None = None,
) -> UiSpecStep:
    """The UI spec for ``settings``' plan. ``report`` gets a line when a design run starts
    and one when it ends. With a ``stack`` that approval will apply, its settings and
    description count instead of the project's. With a ``feature`` its brief is the task,
    ``CONTEXT.md`` stands beside it, and the run answers only with what changes in the approved
    spec; without such a spec it writes the whole one. A bug has no design run. Raises
    PlannerError for what stops planning before an agent starts, the planner's own reasons
    included, and whatever ``runner.run`` raises."""
    if stack is not None:
        settings = stack.settings
        template_description = template_description or stack.design_description
    if not settings.context.ui_spec:
        return UiSpecStep()
    if feature is not None and brief_kind(feature) == "bug":
        return UiSpecStep(reused=BUG_KEEPS)
    workspace = run_data_dir(settings.name, projects_dir)
    path = workspace / UI_SPEC_FILE
    prompts = workspace / PROMPTS_DIR
    planned = feature_task(settings.name, feature, projects_dir=projects_dir) if feature else None
    task = planned.brief.task if planned else read_spec(workspace)
    product = planned.product if planned else None
    existing = load_existing(settings.name, projects_dir=projects_dir, feature=feature)
    if settings.commands.test is None:
        raise PlannerError(NO_TEST_COMMAND)
    present = present_ui(settings) if feature else None
    start: FeatureStart | None = None
    fresh: UiWork | None = None
    if present is not None and feature is not None:
        fresh = UiWork(feature, present.commit, present.digest)
        if present.spec is not None:
            start = feature_start(settings, feature, present, present.spec, existing.kept)
    known = present.images if start and present else ()
    _policy, found = design_policy(settings, home, known, feature)
    try:
        if template_description is None:
            template_description = stored_description(settings.name, projects_dir=projects_dir)
        prompt = _prompt_text(UI_CHANGES_TEMPLATE if start else UI_SPEC_TEMPLATE, prompts)
    except (ContextError, ProjectError, OSError, UnicodeDecodeError) as exc:
        raise PlannerError(str(exc)) from exc
    files = repo_files(settings)
    code_routes = found_routes(settings, files)
    image_notes = described_images(settings, workspace, found.images)
    inputs = _inputs(
        settings,
        task,
        template_description,
        prompt,
        found,
        files,
        code_routes,
        image_notes,
        product,
        start,
    )
    notes = [note] if (note := skipped_note(settings, found.skipped)) else []
    if present is not None and start is None and present.wrong:
        why = "; ".join(present.wrong.values())
        notes.append(
            f"the UI spec on {settings.default_branch} can't be used, so the whole one is "
            f"written: {why}"
        )

    def use(
        data: bytes, work: UiWork | None, run: UiSpecResult | None = None, *more: str
    ) -> UiSpecStep:
        """The draft ``data`` for the planner, or its errors."""
        try:
            parsed = parse_ui_spec(data.decode("utf-8"), reachable=own_ids(work))
        except UnicodeDecodeError as exc:
            return UiSpecStep(error=f"cannot read {path}: {exc}", path=path, run=run)
        problems = list(parsed.problems)
        if parsed.spec is not None:
            images = start.images if start else found.images
            problems += check_references(parsed.spec, images)
            problems += check_sources(parsed.spec, files.tracked)
            work = with_edits(settings, work, parsed.spec)
        if start is not None and work is not None:
            stop = still_built(start.feature, work.screens or (), work.shell, start.in_work)
            if stop is not None:
                return UiSpecStep(error=stop, path=path, run=run)
        errors = [p.message for p in problems if p.level == "error"]
        if parsed.spec is None or errors:
            error = f"fix {path} first: " + "; ".join(errors)
            return UiSpecStep(error=". ".join([error, *more]), path=path, run=run)
        changes = recorded_changes(workspace, data)
        routes = [p.message for p in route_problems(settings, own_part(parsed.spec, work), files)]
        listed = [
            *(f"since the last spec: {change}" for change in changes[:MAX_LISTED]),
            *routes[:MAX_LISTED],
        ]
        return UiSpecStep(
            text=data.decode("utf-8") if parsed.spec.no_ui is None else None,
            summary=describe_ui_spec(parsed.spec, found, len(changes), len(routes), work),
            notes=(*notes, *listed, *more),
            path=path,
            run=run,
            work=work,
        )

    before, record = _read(path), read_record(workspace)
    recorded = read_work(record)
    made_for = recorded.feature if recorded else None
    mine = made_for == feature
    edited = bool(before) and _sha256(before) not in (record.get("draft"), record.get("replaces"))
    changed = record.get("inputs") != inputs
    if edited and not mine and _sha256(before) != record.get("approved"):
        return UiSpecStep(error=_not_mine(path, feature, made_for), path=path)
    if edited and mine:
        if fresh and recorded and fresh.present != recorded.present:
            error = _old_base(fresh.feature, settings.default_branch)
            return UiSpecStep(error=error, path=path)
        why = (
            "the task, the images, the UI files or the prompt changed since "
            f"{UI_SPEC_FILE} was written; delete it to have a new one written"
        )
        more = (why,) if "inputs" in record and changed else ()
        step = use(before, recorded, None, *more)
        return dataclasses.replace(step, reused="edited by you, used as it is")
    if mine and before and _sha256(before) == record.get("draft") and not changed:
        step = use(before, recorded)
        if step.error is None:
            return dataclasses.replace(step, reused="unchanged, reused")
    if feature:
        check_no_links(workspace)
    report(f"design run started, reference images: {len(found.images)}")
    common: dict[str, Any] = {
        "home": home,
        "cancel": cancel,
        "template_description": template_description,
        "code_map": code_map,
        "override_dir": prompts,
        "on_raw": on_raw,
        "on_event": on_event,
        "on_retry": on_retry,
        "image_notes": image_notes,
    }
    try:
        if start is not None:
            result = author_ui_changes(settings, runner, start, task, product or "", **common)
        else:
            # Here a draft is SpoolHQ's own. One from an older format is no help, and a feature
            # starts from nothing that only this machine has.
            previous = None if feature else parse_ui_spec(before.decode("utf-8", "replace")).spec
            result = author_ui_spec(
                settings,
                runner,
                task,
                previous=previous,
                product=product,
                feature=feature,
                **common,
            )
    except ContextError as exc:
        raise PlannerError(str(exc)) from exc
    if cancel.is_set():  # also just after the agent's last word: nothing is written
        error = result.error or "design run ended: cancelled"
        result = dataclasses.replace(result, outcome=Outcome.CANCELLED, text=None, error=error)
    if result.error is not None:
        report(f"design run failed: {result.error}")
        return UiSpecStep(error=result.error, path=path, run=result)
    if result.no_screens is not None:
        summary = f"no screens: {result.no_screens}"
        report(f"design run finished: {summary}")
        return UiSpecStep(summary=summary, notes=tuple(notes), run=result)
    text = result.text or ""
    now = _read(path)
    if now and now != before and not mine:
        step = UiSpecStep(error=_not_mine(path, feature, made_for), path=path, run=result)
    elif now and now != before:
        kept = f"{UI_SPEC_FILE} changed during the design run, so it was kept as it is"
        step = use(now, recorded, result, kept)
    else:
        work = result.work or fresh
        spec = parse_ui_spec(text, reachable=own_ids(work)).spec
        missing = route_problems(settings, own_part(spec, work), files) if spec else []
        routes = [p.message for p in missing]
        brief = planned.brief if planned else None
        _write(workspace, result, text, now, inputs, found, routes, work, brief)
        step = use(text.encode("utf-8"), work, result, *result.notes)
    report(f"design run finished: {step.summary or step.error}")
    return step
