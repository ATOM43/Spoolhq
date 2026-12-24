"""Items the review could not verify, in a ticket that merges all the same (T114).

``waivable`` decides it, from the review's own results; ``run.unattended_allow`` has to name
``unverified_items``. Nothing about the review changes: such an item stays ``not_checked``
and the verdict ``changes_requested``, and only the attempt is ``approved``. No other attempt
is ``approved`` with an item that isn't met, which is how ``unverified_items`` finds them
again, for the merge policy, the unattended summary, ``spool runs show`` and the drawer.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from spoolhq.services.projects import Project
from spoolhq.services.review import ReviewResult
from spoolhq.services.runloop.artifacts import item_result
from spoolhq.services.runs import ArtifactName, Attempt, AttemptStatus, attempt_files

RULE = "unverified_items"


def waivable(reviewed: ReviewResult, *, gates_passed: bool) -> bool:
    """Whether unverified items are all that is wrong. Never with a failed gate, a scope
    finding, a product problem to fix, an item that is not met, or one the reviewer called
    ``not_met`` and code downgraded for missing evidence; and at least one item has to be met."""
    results = [item.result for item in reviewed.items]
    return (
        gates_passed
        and not reviewed.scope_findings
        and not reviewed.to_fix()
        and "not_met" not in results
        and "met" in results
        and "not_checked" in results
        and all(item.said != "not_met" for item in reviewed.items)
    )


def waived(project: Project, reviewed: ReviewResult, *, gates_passed: bool) -> bool:
    """``waivable``, in unattended mode with ``unverified_items`` allowed."""
    allowed = project.run.unattended and RULE in project.run.unattended_allow
    return allowed and waivable(reviewed, gates_passed=gates_passed)


@dataclass(frozen=True)
class Unverified:
    index: int
    item: str
    reason: str
    """Why the review could not verify it."""


def unverified_items(attempts: Sequence[Attempt]) -> list[Unverified]:
    """The unverified items the last of a run's ``attempts`` went on to the merge with."""
    if not attempts or attempts[-1].status is not AttemptStatus.APPROVED:
        return []
    path = attempt_files(attempts[-1].workspace, attempts[-1]).get(ArtifactName.REVIEW.value)
    if path is None:
        return []
    try:
        return [
            Unverified(int(i["index"]), str(i["item"]), str(i.get("downgraded") or i["reason"]))
            for i in json.loads(path.read_text(encoding="utf-8")).get("items", [])
            if item_result(i) == "not_checked"
        ]
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return []  # a damaged file hides the mark, not the run


def describe_unverified(found: Sequence[Unverified]) -> list[str]:
    """The lines ``spool runs show`` prints."""
    if not found:
        return []
    lines = ["⚠ Unverified items (the review could not check them):"]
    return lines + [f"  {u.index}. {u.item} — {' '.join(u.reason.split())}" for u in found]
