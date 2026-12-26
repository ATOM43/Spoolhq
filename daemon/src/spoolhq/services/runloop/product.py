"""The product around a ticket (T120): what the reviewer is shown of it, and the problems a
review found there, for the implementer that has to fix them.

``product_view`` collects it for the run loop and ``spool review``. ``rejections`` reads why
a ticket was sent back so far, and ``asked_before`` the problems among that. A problem a review left
for another ticket (``covered_by``) or let through as a follow-up is never stored again:
``left_for`` and ``follow_ups`` read them from the approved review of each merged ticket.
"""

import json
import logging
from collections.abc import Collection, Iterator
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path
from typing import Any

from spoolhq.services.context import PlanTicket, ProductNote, ProductView, read_repo_docs
from spoolhq.services.git import CommitFiles
from spoolhq.services.notes import NotesHome, recorded_decisions
from spoolhq.services.projects import Project
from spoolhq.services.review import Evidence, ProblemKind, ProductProblem
from spoolhq.services.runloop.artifacts import item_result, stored_problems
from spoolhq.services.runs import (
    ArtifactName,
    Attempt,
    AttemptStatus,
    Run,
    RunKind,
    RunLog,
    RunStatus,
    attempt_files,
)
from spoolhq.services.tickets import list_tickets

logger = logging.getLogger(__name__)

ALL = 100_000
MAX_LEFT = 10
MAX_ASKED = 10


def product_view(
    project: Project,
    projects_dir: Path,
    folder: Path,
    *,
    base: str,
    changed: Collection[str],
    home: NotesHome,
    code_map: str | None,
) -> ProductView:
    """The product around the ticket whose work is in ``folder``. ``base`` is the commit its
    change starts from, ``changed`` the files in it: a notes file among them is left out."""
    files = CommitFiles(folder, base)
    return ProductView(
        tickets=tuple(
            PlanTicket(t.id, t.meta.title, t.meta.status, t.body, tuple(t.meta.depends_on))
            for t in list_tickets(project.name, projects_dir=projects_dir).tickets
        ),
        base_files=files.files(),
        repo_docs=read_repo_docs(folder, project.context.decisions_lines, home, skip=changed),
        progress_entries=project.context.progress_entries,
        decisions_lines=project.context.decisions_lines,
        code_map=code_map,
        code_map_chars=project.context.code_map_chars,
        decisions=recorded_decisions(files, home),
    )


def _note(problem: ProductProblem, ticket_id: str = "") -> ProductNote:
    return ProductNote(
        kind=problem.kind,
        file=problem.file,
        location=problem.location,
        against_file=problem.against.file,
        against_location=problem.against.location,
        problem=problem.problem,
        fix=problem.fix,
        ticket_id=ticket_id,
        when=problem.when or "",
    )


def sent_back(reviewed: dict[str, Any]) -> tuple[ProductNote, ...]:
    """The problems a stored ``review.json`` sent back; those left for a ticket and the
    follow-ups aren't."""
    return tuple(_note(p) for p in stored_problems(reviewed) or [] if p.sent_back)


@dataclass(frozen=True)
class Rejection:
    """Why a review sent one attempt back, from its stored ``review.json``; untrusted."""

    attempt: Attempt
    problems: tuple[ProductNote, ...]
    scope: tuple[tuple[str, str], ...]
    """Each finding's file and reason."""
    unmet: tuple[int, ...]
    """The "Done when" items that were not met or not checked."""


def rejections(run_log: RunLog, ticket_id: str) -> list[Rejection]:
    """The ticket's attempts that a review sent back, over all its runs, newest first. A
    review that can't be read is skipped with a log line."""
    found: list[Rejection] = []
    for run in run_log.list_runs(ticket_id=ticket_id, limit=ALL):  # newest first
        for attempt in reversed(run_log.list_attempts(run.id)):
            if attempt.status is not AttemptStatus.CHANGES_REQUESTED:
                continue
            try:
                path = attempt_files(attempt.workspace, attempt)[ArtifactName.REVIEW.value]
                reviewed = json.loads(path.read_text(encoding="utf-8"))
                number = str(attempt.number)
                found.append(
                    Rejection(
                        attempt,
                        tuple(replace(note, attempt=number) for note in sent_back(reviewed)),
                        tuple(
                            (str(f["file"]), str(f["reason"]))
                            for f in reviewed.get("scope_findings") or []
                        ),
                        tuple(
                            int(item["index"])
                            for item in reviewed.get("items") or []
                            if item_result(item) != "met"
                        ),
                    )
                )
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                logger.warning(
                    "skipped the review of %s attempt %d (run %d): %r",
                    ticket_id,
                    attempt.number,
                    run.id,
                    exc,
                )
    return found


def asked_before(run_log: RunLog, ticket_id: str) -> tuple[ProductNote, ...]:
    """The product problems that sent earlier attempts of ``ticket_id`` back: the newest
    ``MAX_ASKED``, newest first, an exact repeat only once (its newest)."""
    notes = [note for found in rejections(run_log, ticket_id) for note in found.problems]
    return tuple(dict.fromkeys(notes))[:MAX_ASKED]


def _merged_problems(run_log: RunLog) -> Iterator[tuple[str, list[ProductProblem]]]:
    """Each merged ticket and the problems its approved review found, newest merge first, from
    the ticket's latest run. A review that can't be read is skipped with a log line."""
    latest: dict[str, Run] = {}
    for run in run_log.list_runs(limit=ALL):  # newest first
        if run.kind is RunKind.TICKET:
            latest.setdefault(run.ticket_id, run)
    merged = [run for run in latest.values() if run.status is RunStatus.DONE]
    for run in sorted(merged, key=lambda run: (run.ended_at or "", run.id), reverse=True):
        attempts = run_log.list_attempts(run.id)
        if not attempts or attempts[-1].status is not AttemptStatus.APPROVED:
            continue  # no approved review
        try:
            path = attempt_files(attempts[-1].workspace, attempts[-1])[ArtifactName.REVIEW.value]
            found = stored_problems(json.loads(path.read_text(encoding="utf-8"))) or []
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            logger.warning("skipped the review of %s (run %d): %r", run.ticket_id, run.id, exc)
            continue
        yield run.ticket_id, found


def left_for(run_log: RunLog, ticket_id: str) -> tuple[ProductNote, ...]:
    """What the reviews of merged tickets left for ``ticket_id``: the newest ``MAX_LEFT``,
    newest first."""
    left = (
        _note(problem, merged)
        for merged, problems in _merged_problems(run_log)
        for problem in problems
        if problem.covered_by == ticket_id
    )
    return tuple(islice(left, MAX_LEFT))


@dataclass(frozen=True)
class FollowUp:
    """An edge case the review of a merged ticket found and didn't hold it for; untrusted."""

    ticket_id: str
    kind: ProblemKind
    file: str
    location: str
    against: Evidence
    problem: str
    when: str | None
    fix: str


def follow_ups(run_log: RunLog) -> tuple[FollowUp, ...]:
    """Every follow-up of the project's merged tickets, newest first."""
    return tuple(
        FollowUp(merged, p.kind, p.file, p.location, p.against, p.problem, p.when, p.fix)
        for merged, problems in _merged_problems(run_log)
        for p in problems
        if p.follow_up
    )
