"""The product around a ticket (T120): what the reviewer is shown of it, and the problems a
review found there, for the implementer that has to fix them.

``product_view`` collects it for the run loop and ``spool review``. ``rejections`` reads why
a ticket was sent back so far, and ``asked_before`` the problems among that. A problem a review left
for another ticket (``covered_by``) is never stored again: ``left_for`` reads it from the
approved review of each merged ticket.
"""

import json
import logging
from collections.abc import Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from spoolhq.services.context import PlanTicket, ProductNote, ProductView, read_repo_docs
from spoolhq.services.git import CommitFiles
from spoolhq.services.notes import NotesHome
from spoolhq.services.projects import Project
from spoolhq.services.runloop.artifacts import item_result
from spoolhq.services.runs import (
    ArtifactName,
    Attempt,
    AttemptStatus,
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
    return ProductView(
        tickets=tuple(
            PlanTicket(t.id, t.meta.title, t.meta.status, t.body, tuple(t.meta.depends_on))
            for t in list_tickets(project.name, projects_dir=projects_dir).tickets
        ),
        base_files=CommitFiles(folder, base).files(),
        repo_docs=read_repo_docs(folder, project.context.decisions_lines, home, skip=changed),
        progress_entries=project.context.progress_entries,
        decisions_lines=project.context.decisions_lines,
        code_map=code_map,
        code_map_chars=project.context.code_map_chars,
    )


def _note(problem: dict[str, Any], ticket_id: str = "") -> ProductNote:
    return ProductNote(
        kind=str(problem["kind"]),
        file=str(problem["file"]),
        location=str(problem["location"]),
        against_file=str(problem["against"]["file"]),
        against_location=str(problem["against"]["location"]),
        problem=str(problem["problem"]),
        fix=str(problem["fix"]),
        ticket_id=ticket_id,
    )


def sent_back(reviewed: dict[str, Any]) -> tuple[ProductNote, ...]:
    """The problems a stored ``review.json`` sent back; those left for a ticket aren't."""
    found = reviewed.get("product_problems") or []
    return tuple(_note(p) for p in found if p.get("covered_by") is None)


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


def left_for(run_log: RunLog, ticket_id: str) -> tuple[ProductNote, ...]:
    """What the reviews of merged tickets left for ``ticket_id``: the newest ``MAX_LEFT``,
    newest first, from each merged ticket's latest run."""
    latest: dict[str, Any] = {}
    for run in run_log.list_runs(limit=ALL):  # newest first
        if run.kind is RunKind.TICKET:
            latest.setdefault(run.ticket_id, run)
    merged = [run for run in latest.values() if run.status is RunStatus.DONE]
    left: list[ProductNote] = []
    for run in sorted(merged, key=lambda run: (run.ended_at or "", run.id), reverse=True):
        attempts = run_log.list_attempts(run.id)
        if not attempts or attempts[-1].status is not AttemptStatus.APPROVED:
            continue  # no approved review
        try:
            path = attempt_files(attempts[-1].workspace, attempts[-1])[ArtifactName.REVIEW.value]
            found = json.loads(path.read_text(encoding="utf-8")).get("product_problems") or []
            left += [_note(p, run.ticket_id) for p in found if p.get("covered_by") == ticket_id]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            logger.warning("skipped the review of %s (run %d): %r", run.ticket_id, run.id, exc)
        if len(left) >= MAX_LEFT:
            break
    return tuple(left[:MAX_LEFT])
