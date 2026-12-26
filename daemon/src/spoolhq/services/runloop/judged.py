"""A ticket's "Done when" items as they are judged, for the drawer (T130): the text the
resolver gave them, the ticket file's own text when that differs, and the last review's
verdict on exactly that text, also after the merge."""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from spoolhq.services.git import GitError
from spoolhq.services.projects import Project
from spoolhq.services.review import ItemResult
from spoolhq.services.runloop.artifacts import ReviewItem, review_report
from spoolhq.services.runloop.resolver import as_judged
from spoolhq.services.runs import ArtifactName, Attempt, RunLog, attempt_files
from spoolhq.services.tickets import Ticket


@dataclass(frozen=True)
class JudgedItem:
    text: str
    before: str | None
    """The ticket file's text, when the resolver changed the item."""
    check: str | None
    result: ItemResult | None
    """None: no review has judged this text yet."""
    reason: str | None


def _last_review(attempts: Sequence[Attempt]) -> list[ReviewItem]:
    """The items of the newest review that finished; one that stopped has none."""
    for attempt in reversed(attempts):
        path = attempt_files(attempt.workspace, attempt).get(ArtifactName.REVIEW.value)
        if path is None:
            continue
        try:
            report = review_report(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            continue  # a damaged file: an older review says more than none
        if report.stopped is None:
            return report.items
    return []


def judged_items(project: Project, run_log: RunLog, ticket: Ticket) -> list[JudgedItem]:
    """Every item of ``ticket``, in order. A verdict on another text doesn't count: the item
    was edited since."""
    runs = run_log.list_runs(ticket_id=ticket.id, limit=1)
    run_id = runs[0].id if runs else None
    try:
        now = as_judged(ticket, project, project.repo_path, run_log, run_id).done_when
    except (GitError, OSError):
        now = ticket.done_when  # a repo that is gone or broken: the ticket still shows
    reviewed = _last_review(run_log.list_attempts(run_id)) if run_id is not None else []
    verdicts = {item.text: item for item in reviewed}
    found = []
    for old, new in zip(ticket.done_when, now, strict=True):
        verdict = verdicts.get(new.text)
        found.append(
            JudgedItem(
                text=new.text,
                before=old.text if old.text != new.text else None,
                check=new.check,
                result=verdict.result if verdict else None,
                reason=(verdict.downgraded or verdict.reason) if verdict else None,
            )
        )
    return found
