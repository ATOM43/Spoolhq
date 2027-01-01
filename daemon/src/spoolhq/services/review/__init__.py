"""Review: a second, independent agent checks a ticket's diff against its "Done when" list
and its scope; code computes the verdict from what it reports.

``review()`` runs a fresh, read-only agent (Read, Glob, Grep) in the worktree with the
ticket, the gate results, the diff and the product around it, and returns a validated
``ReviewResult``. It never sees the implementer's transcript, summary or progress note. This package
imports only ``services.agents``, ``services.context`` and ``services.notes``. See
``docs/review.md``.
"""

from spoolhq.services.review.diff import DIFF_MAX_CHARS, trim_diff
from spoolhq.services.review.model import (
    BugProofView,
    Evidence,
    GateLine,
    ItemResult,
    ItemVerdict,
    ProblemKind,
    ProblemWeight,
    ProductProblem,
    ReviewInputs,
    ReviewResult,
    ScopeFinding,
    Verdict,
)
from spoolhq.services.review.reviewer import (
    DEFAULT_BUDGET,
    REVIEWER_TEMPLATE,
    render_review_prompt,
    review,
)
from spoolhq.services.review.verdict import (
    CheckedReview,
    InvalidReview,
    ParsedReview,
    always_in_scope,
    check_review,
    compute_verdict,
    parse_review,
    plan_problem,
)

__all__ = [
    "DEFAULT_BUDGET",
    "DIFF_MAX_CHARS",
    "REVIEWER_TEMPLATE",
    "CheckedReview",
    "Evidence",
    "BugProofView",
    "GateLine",
    "InvalidReview",
    "ItemResult",
    "ItemVerdict",
    "ParsedReview",
    "ProblemKind",
    "ProblemWeight",
    "ProductProblem",
    "ReviewInputs",
    "ReviewResult",
    "ScopeFinding",
    "Verdict",
    "always_in_scope",
    "check_review",
    "compute_verdict",
    "parse_review",
    "plan_problem",
    "render_review_prompt",
    "review",
    "trim_diff",
]
