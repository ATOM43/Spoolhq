"""The implementer's prompt for the next attempt: what went wrong last time, the
repository's notes and the code map. The code map is built in the run's worktree before
the first attempt and updated before a retry only if the code changed since; see
``docs/codegraph.md``.
"""

import json
import threading
from pathlib import Path
from typing import Any

from spoolhq.services.codegraph import IsStopped, NoCodeMap, Say, Stopped, refresh
from spoolhq.services.context import (
    ContextInputs,
    DependencyView,
    FailedCommand,
    GateFailure,
    InterruptedCommand,
    PreviousAttempt,
    ReviewNote,
    SetupView,
    TicketView,
    build_implementer_prompt,
    read_repo_docs,
)
from spoolhq.services.gates import CaseError, case_path, excerpt_summary, fit_excerpts, redact
from spoolhq.services.git import conflict_files, hides_plan, run_git
from spoolhq.services.projects import Project, plan_in, spec_text
from spoolhq.services.runloop.acceptance import worktree_cases
from spoolhq.services.runloop.artifacts import item_result
from spoolhq.services.runloop.bug_proof import for_bug
from spoolhq.services.runloop.commands import agent_commands
from spoolhq.services.runloop.failing import changed_tests, failing_names, shown
from spoolhq.services.runloop.model import RunContext, record_phase
from spoolhq.services.runloop.pages import page_markers
from spoolhq.services.runloop.product import asked_before, left_for, sent_back
from spoolhq.services.runloop.retries import max_attempts
from spoolhq.services.runloop.screens import ticket_ui
from spoolhq.services.runloop.setup import setup_of
from spoolhq.services.runloop.withdrawals import one_line
from spoolhq.services.runs import (
    ArtifactName,
    Attempt,
    AttemptKind,
    AttemptStatus,
    EventKind,
    RunLog,
    attempt_files,
)
from spoolhq.services.stack import SETUP_COMMANDS, find_justfile, waiting_commands
from spoolhq.services.tickets import brief_text, list_tickets

PROMPTS_DIR = "prompts"
NOTE_CHARS = 400


CODE_MAP = "code_map"
"""The phase of every line about the code map; the app shows them as notes."""
NO_MAP = "no code map"


def _map(source: Path, workspace: Path, home: Path, say: Say, stopped: IsStopped) -> str | None:
    """The map of ``source``, or None after one line with the reason. Raises Stopped."""
    try:
        built = refresh(source, workspace, home, say=say, stopped=stopped)
        # The last line is what `spool run status` shows while the agent works.
        say(f"mapped the code in {built.seconds:.0f} s")
        return built.text
    except NoCodeMap as exc:  # it can quote Graphify's output, so what is in the code
        why = str(exc)
        line = why if why.startswith(NO_MAP) else f"{NO_MAP}: {why}"
        say(redact(one_line(line, NOTE_CHARS)))
        return None


def _had_none(ctx: RunContext) -> bool:
    """The run said already that it has no map, before a restart or a pause."""
    events = ctx.run_log.events_since(0, run_id=ctx.run.id, limit=100_000)
    lines = [e.payload for e in events if e.kind is EventKind.RUN_PHASE]
    return any(p.get("phase") == CODE_MAP and NO_MAP in str(p.get("text")) for p in lines)


def code_map(ctx: RunContext) -> str | None:
    """The code map for the next attempt; None when it is off or there is none.

    Reused while the worktree's HEAD is the same and nothing is uncommitted; a worktree
    with uncommitted changes (a merge being resolved) is always updated. Once there was
    no map (no download, failed, timed out), the run doesn't try again: one note, and
    no second timeout. Raises Stopped when the run is cancelled, paused or shut down
    meanwhile (``machine.drive``).
    """
    if not ctx.project.context.code_map_chars:
        return None
    if ctx.code_map is None and _had_none(ctx):
        ctx.code_map = (None, None)
    if ctx.code_map is not None and ctx.code_map[1] is None:
        return None
    path = ctx.worktree.path
    head = run_git(("rev-parse", "HEAD"), path).check().stdout.strip()
    clean = not run_git(("status", "--porcelain"), path).check().stdout.strip()
    key = head if clean else None
    if key is None or ctx.code_map is None or ctx.code_map[0] != key:
        attempt, flags = ctx.run_log.list_attempts(ctx.run.id)[-1], ctx.flags

        def say(line: str) -> None:
            ctx.phase(CODE_MAP, f"{ctx.ticket_id} · {line}", attempt)

        def stopped() -> bool:
            return flags.cancel.is_set() or flags.pause.is_set() or flags.stop.is_set()

        ctx.code_map = (key, _map(path, ctx.workspace, ctx.home, say, stopped))
    return ctx.code_map[1]


def plan_notes(run_log: RunLog, attempt: Attempt) -> Say:
    """For ``folder_code_map``: its lines go into a planning's or a drafting's run."""
    return lambda line: record_phase(run_log, attempt.run_id, CODE_MAP, line, attempt)


def folder_code_map(
    project: Project,
    workspace: Path,
    home: Path,
    *,
    say: Say,
    folder: Path | None = None,
    cancel: threading.Event | None = None,
) -> str | None:
    """The code map of ``folder``, the project's checkout by default, outside a run (the planner
    and ``spool review``; read-only, Graphify writes only to the cache); None when it is off,
    unavailable (``say`` gets the reason) or cancelled."""
    if not project.context.code_map_chars:
        return None
    stopped = (cancel or threading.Event()).is_set
    try:
        return _map(folder or project.repo_path, workspace, home, say, stopped)
    except Stopped:
        return None


def _review_notes(reviewed: dict[str, Any]) -> tuple[ReviewNote, ...]:
    """The items not met or not checked, then the changes outside the ticket's scope."""
    notes = []
    for item in reviewed.get("items", []):
        if (result := item_result(item)) != "met":
            why = f" ({item['downgraded']})" if item.get("downgraded") else ""
            label = result.replace("_", " ")
            notes.append(ReviewNote(item["item"], False, item["reason"] + why, label))
    for finding in reviewed.get("scope_findings", []):
        notes.append(ReviewNote(finding["file"], False, finding["reason"], "out of scope, undo it"))
    return tuple(notes)


def _has_results(ctx: RunContext, attempt: Attempt) -> bool:
    return ArtifactName.GATES.value in attempt_files(ctx.workspace, attempt)


def _read_its_notes(attempt: Attempt) -> bool:
    """Its agent got the notes there were and finished: one that was cut off didn't, but one
    held for a person's approval of its dependencies did."""
    held = (attempt.lock or {}).get("status") in ("awaiting_approval", "approved", "declined")
    cut_off = attempt.status in (AttemptStatus.RUNNING, AttemptStatus.INTERRUPTED)
    return attempt.agent_started and (held or not cut_off)


def _unread(ctx: RunContext) -> dict[str, str]:
    """The notes of a person, a pull request's review and the resolver (stored by approval.py,
    polling.py and resolver.py) that no agent of the run has got yet, by kind (T126)."""
    events = ctx.run_log.events_since(0, run_id=ctx.run.id, limit=100_000)
    read = {a.id for a in ctx.run_log.list_attempts(ctx.run.id) if _read_its_notes(a)}
    started = [e.id for e in events if e.kind is EventKind.ATTEMPT_STARTED and e.attempt_id in read]
    after = max(started, default=0)
    logged = [e.payload for e in events if e.kind is EventKind.LOG and e.id > after]
    found: dict[str, str] = {}
    for key in ("pr_review", "user_note", "resolver_note"):
        if notes := dict.fromkeys(str(payload[key]) for payload in logged if key in payload):
            found[key] = "\n\n".join(notes)
    return found


def previous_attempt(
    ctx: RunContext, kind: AttemptKind, number: int | None = None
) -> PreviousAttempt | None:
    """What went wrong last time, read from the last finished attempt's files."""
    if kind is AttemptKind.INITIAL:
        return None
    finished = [
        attempt
        for attempt in ctx.run_log.list_attempts(ctx.run.id)
        if attempt.status not in (AttemptStatus.RUNNING, AttemptStatus.INTERRUPTED)
        or (attempt.lock or {}).get("status") == "declined"  # held for a person (T97)
    ]
    if not finished:
        return None
    # One that ended before its agent started, without results, says nothing about the work.
    last = next((a for a in reversed(finished) if a.agent_started or _has_results(ctx, a)), None)
    last = last or finished[-1]
    files = attempt_files(ctx.workspace, last)
    gates: dict[str, Any] = {}
    reviewed: dict[str, Any] = {}
    if ArtifactName.GATES.value in files:
        gates = json.loads(files[ArtifactName.GATES.value].read_text(encoding="utf-8"))
    if ArtifactName.REVIEW.value in files:
        reviewed = json.loads(files[ArtifactName.REVIEW.value].read_text(encoding="utf-8"))
    note = None
    conflicts: tuple[str, ...] = ()
    if kind is AttemptKind.CONFLICT_RETRY:
        conflicts = conflict_files(ctx.worktree.path)
        note = (
            f"SpoolHQ merged the latest {ctx.project.default_branch} into your branch and these "
            "files conflict. Resolve every conflict marker in them and keep the intent of both "
            "sides; don't run git commands that change anything."
        )
    elif (last.lock or {}).get("status") == "declined":
        note = (
            "A person declined the dependencies your last attempt added, so SpoolHQ put the "
            "manifests back as they were; do the work without them, as their note says."
        )
    elif gates.get("refused"):
        note = (
            f"SpoolHQ refused your last attempt: {gates['stopped']}. Your changes so far are "
            "committed; continue from them, undo what it was refused for, and "
            "end with the run note."
        )
    elif "stopped" in gates:
        note = (
            f"Your last attempt stopped before the checks ran ({gates['stopped']}). "
            "Your changes so far are committed; continue from them."
        )
    elif "stopped" in reviewed:
        note = (
            f"The reviewer stopped before giving a verdict ({reviewed['stopped']}). "
            'Check your work against every "Done when" item.'
        )
    commands = agent_commands(ctx.run_log, last)
    failures = gates.get("failures", [])
    fitted = fit_excerpts([failure["output_excerpt"] for failure in failures])
    tests = failing_names(gates.get("results", []))
    earlier = [attempt for attempt in finished if attempt.id < last.id]
    feedback = _unread(ctx)
    if "resolver_note" in feedback:  # an agent's (T95), so never shown as the user's
        note = "\n\n".join(filter(None, [note, feedback["resolver_note"]]))
    return PreviousAttempt(
        kind=kind.value,
        number=last.number,
        failing_tests=tuple(shown(name) for name in tests),
        failing_changes=changed_tests(ctx.workspace, gates, earlier) if failures else None,
        gate_failures=tuple(
            GateFailure(
                **{**failure, "output_excerpt": text},
                summary=excerpt_summary(failure["output_excerpt"]),
            )
            for failure, text in zip(failures, fitted, strict=True)
        ),
        review_notes=_review_notes(reviewed),
        product_problems=sent_back(reviewed),
        conflict_files=conflicts,
        system_note=note,
        pr_review=feedback.get("pr_review"),
        user_note=feedback.get("user_note"),
        attempt=number,
        budget=max_attempts(ctx),
        failure_class=str(last.failure["class"]) if last.failure else None,
        format_command=ctx.project.commands.format,
        lint_command=ctx.project.commands.lint,
        denied=tuple(commands["denied"]),
        failed_commands=tuple(FailedCommand(**entry) for entry in commands["failed"]),
        interrupted_commands=tuple(
            InterruptedCommand(**entry) for entry in commands["interrupted"]
        ),
    )


def _acceptance(ctx: RunContext) -> tuple[str, str] | None:
    """The ticket's case file and the folder it is in, when the worktree has the file."""
    folder = ctx.project.gates.acceptance_dir
    path = case_path(folder, ctx.ticket_id)
    return (path, folder) if (ctx.worktree.path / path).is_file() else None


def _withdrawn(ctx: RunContext) -> tuple[tuple[str, str], ...]:
    """The name and reason of each case that won't run; none when the file is invalid, which
    the gate reports."""
    try:
        found = worktree_cases(ctx.worktree.path, ctx.project, ctx.ticket)
    except CaseError:
        return ()
    briefs = [w.brief() for w in found[2]] if found else []
    return tuple((w["case"], w["reason"]) for w in briefs)


def _setup(ctx: RunContext) -> SetupView | None:
    setup = setup_of(ctx)
    if setup is None:
        return None
    if not setup.existing:
        return SetupView(tuple(setup.listed()), ctx.not_installed)
    commands, root = ctx.project.commands, ctx.worktree.path
    recipes = waiting_commands(setup, commands)
    return SetupView(
        tuple(setup.listed()),
        ctx.not_installed,
        existing=True,
        justfile=find_justfile(path.name for path in root.iterdir() if path.is_file()),
        recipes=tuple(recipes),
        own=tuple(
            (name, command)
            for name in SETUP_COMMANDS
            if name not in recipes and (command := getattr(commands, name))
        ),
    )


def implementer_prompt(ctx: RunContext, attempt: Attempt, *, network: bool) -> str:
    """``network``: the agent's sandbox setting (``AgentPolicy.has_network``). Without it
    the commands that start the app can't run there, so the prompt leaves them out and
    says SpoolHQ runs the smoke check itself (T98), and which tests can't run there."""
    kind = attempt.kind
    listing = list_tickets(ctx.project.name, projects_dir=ctx.projects_dir)
    by_id = {ticket.id: ticket for ticket in listing.tickets}
    meta = ctx.ticket.meta
    # The ticket's committed notes: untracked and git-ignored files never reach the prompt.
    repo = ctx.worktree.path
    previous = previous_attempt(ctx, kind, attempt.number)
    shown = previous.product_problems if previous else ()  # the last review's
    asked = asked_before(ctx.run_log, ctx.ticket_id)
    ui, missing = ticket_ui(ctx.project, ctx.projects_dir, ctx.ticket)
    for line in missing:
        ctx.phase("ui_spec", f"{ctx.ticket_id} · UI spec · {line}", attempt)
    setup = _setup(ctx)
    inputs = ContextInputs(
        ticket=TicketView(
            id=ctx.ticket_id,
            title=meta.title,
            body=ctx.ticket.body,
            depends_on=tuple(
                DependencyView(dep, by_id[dep].meta.title, by_id[dep].meta.status)
                if dep in by_id
                else DependencyView(dep, "(not found)", "missing")
                for dep in meta.depends_on
            ),
            review_required=meta.review_required,
            inputs=tuple(meta.inputs),
            # Unblocked before its first attempt: there is no previous one to say it with.
            note=None if previous else _unread(ctx).get("user_note"),
        ),
        # A blank or starter CONTEXT.md is no spec: its section is left out.
        spec=spec_text(ctx.project.name, projects_dir=ctx.projects_dir),
        feature=brief_text(plan_in(ctx.workspace), meta.feature),
        repo_docs=read_repo_docs(repo, ctx.project.context.decisions_lines, ctx.notes_home),
        commands=ctx.project.commands.for_implementer(network=network),
        offline=not network,
        plan_hidden=hides_plan(repo),
        bug_proof=for_bug(ctx),
        smoke_by_spoolhq=not network and bool(ctx.project.commands.smoke),
        previous=previous,
        max_chars=ctx.project.context.max_chars,
        progress_entries=ctx.project.context.progress_entries,
        decisions_lines=ctx.project.context.decisions_lines,
        code_map=code_map(ctx),
        code_map_chars=ctx.project.context.code_map_chars,
        decision_areas=tuple(ctx.project.notes.decision_areas),
        acceptance=_acceptance(ctx),
        withdrawn_cases=_withdrawn(ctx),
        left_problems=left_for(ctx.run_log, ctx.ticket_id),
        setup=setup,
        not_installed=None if setup else ctx.not_installed,
        ui=ui,
        markers=page_markers(ctx.project, ctx.ticket),
        asked_before=tuple(note for note in asked if note not in shown),
    )
    return build_implementer_prompt(inputs, override_dir=ctx.workspace / PROMPTS_DIR).text
