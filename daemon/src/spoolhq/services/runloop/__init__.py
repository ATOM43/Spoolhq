"""Run loop: takes one ready ticket through worktree → implementer → gates → reviewer.

``RunLoop`` runs each project's active run in a worker thread inside the daemon, with
retries, pause, resume (after a usage limit or a crash), cancel and discard, and hands
an approved attempt to an ``Integrator`` (``Delivery``: one squash commit on the local
default branch or GitHub, unless the merge policy in ``policy.py`` wants a person). The
state machine itself is plain functions over a ``RunContext`` in ``machine.py``. This is
the one service that imports the others; no service imports it. See ``docs/run-loop.md``.
"""

from spoolhq.services.runloop.acceptance import (
    MainCases,
    author_plan,
    case_counts,
    cases_to_write,
    main_cases,
    main_withdrawn,
    review_cases,
)
from spoolhq.services.runloop.approval import approve, reject, unblock
from spoolhq.services.runloop.artifacts import (
    DiffReport,
    GatesReport,
    ReviewReport,
    diff_report,
    gates_report,
    review_report,
)
from spoolhq.services.runloop.auditing import AuditJob, AuditJobs
from spoolhq.services.runloop.confirming import go_on
from spoolhq.services.runloop.deleting import ProjectDeletions
from spoolhq.services.runloop.delivered import publish_at_start, tags_problem
from spoolhq.services.runloop.delivery import Delivery
from spoolhq.services.runloop.describing import DescribeJob, DescribeJobs
from spoolhq.services.runloop.details import TicketGit, TicketRuns, ticket_runs
from spoolhq.services.runloop.drafting import AgentNotReadyError, DraftJob, DraftJobs
from spoolhq.services.runloop.features import (
    FeatureStatus,
    discard_in_daemon,
    edit_in_daemon,
    feature_status,
)
from spoolhq.services.runloop.guards import off_limits
from spoolhq.services.runloop.history import HistoryKind, describe_history, ticket_history
from spoolhq.services.runloop.integration import LocalIntegrator, recover_integrations
from spoolhq.services.runloop.integrator import (
    HoldForIntegration,
    IntegrationResult,
    IntegrationStatus,
    Integrator,
)
from spoolhq.services.runloop.judged import JudgedItem, judged_items
from spoolhq.services.runloop.lock import RUN_LOCK, take_run_lock
from spoolhq.services.runloop.lock_text import describe_lock
from spoolhq.services.runloop.loop import RunLoop
from spoolhq.services.runloop.machine import drive, next_kind
from spoolhq.services.runloop.model import (
    Agents,
    CannotUnblockError,
    Current,
    Ending,
    EndKind,
    Flags,
    Merged,
    Mode,
    NotBlockedError,
    NotFoundError,
    RunActiveError,
    RunContext,
    RunLoopError,
)
from spoolhq.services.runloop.moving import PlanMoves
from spoolhq.services.runloop.pages import due_ui, page_markers
from spoolhq.services.runloop.planning import PlanJobs, PlanRun
from spoolhq.services.runloop.policy import (
    DeliveryMode,
    PolicyDecision,
    RuleHit,
    delivery_mode,
    describe,
    evaluate,
    path_matches,
)
from spoolhq.services.runloop.polling import GitHubPoller
from spoolhq.services.runloop.product import (
    FollowUp,
    asked_before,
    follow_ups,
    left_for,
    product_view,
)
from spoolhq.services.runloop.prompting import folder_code_map
from spoolhq.services.runloop.queue import Then, leave, unblock_several
from spoolhq.services.runloop.resolutions import (
    Resolution,
    describe_resolutions,
    ticket_resolutions,
)
from spoolhq.services.runloop.resolver import as_judged
from spoolhq.services.runloop.restore import restore_paused
from spoolhq.services.runloop.resume import RESUME_DELAY, ResumeTimer
from spoolhq.services.runloop.screens import ticket_ui
from spoolhq.services.runloop.shutdown import cancel_all
from spoolhq.services.runloop.ui_spec import UiSpecStep, ensure_ui_spec
from spoolhq.services.runloop.ui_text import UiText, read_ui_text, save_ui_text
from spoolhq.services.runloop.unverified import (
    Unverified,
    describe_unverified,
    unverified_items,
)
from spoolhq.services.runloop.withdrawals import Withdrawn, describe_withdrawn, run_withdrawn

__all__ = [
    "CannotUnblockError",
    "JudgedItem",
    "judged_items",
    "Then",
    "leave",
    "unblock_several",
    "describe_history",
    "HistoryKind",
    "ticket_history",
    "MainCases",
    "author_plan",
    "case_counts",
    "cases_to_write",
    "main_cases",
    "main_withdrawn",
    "review_cases",
    "folder_code_map",
    "FollowUp",
    "asked_before",
    "follow_ups",
    "left_for",
    "product_view",
    "UiSpecStep",
    "ensure_ui_spec",
    "Unverified",
    "describe_unverified",
    "unverified_items",
    "Withdrawn",
    "describe_withdrawn",
    "run_withdrawn",
    "AgentNotReadyError",
    "DescribeJob",
    "AuditJob",
    "AuditJobs",
    "DescribeJobs",
    "DraftJob",
    "DraftJobs",
    "DiffReport",
    "GatesReport",
    "ReviewReport",
    "diff_report",
    "gates_report",
    "review_report",
    "RESUME_DELAY",
    "RUN_LOCK",
    "Agents",
    "Current",
    "Delivery",
    "DeliveryMode",
    "EndKind",
    "Ending",
    "Flags",
    "GitHubPoller",
    "HoldForIntegration",
    "IntegrationResult",
    "IntegrationStatus",
    "Integrator",
    "LocalIntegrator",
    "Merged",
    "Mode",
    "NotBlockedError",
    "NotFoundError",
    "FeatureStatus",
    "discard_in_daemon",
    "edit_in_daemon",
    "feature_status",
    "PlanJobs",
    "UiText",
    "read_ui_text",
    "save_ui_text",
    "PlanRun",
    "PolicyDecision",
    "PlanMoves",
    "ProjectDeletions",
    "Resolution",
    "ResumeTimer",
    "RunActiveError",
    "RunContext",
    "RunLoop",
    "RunLoopError",
    "RuleHit",
    "approve",
    "as_judged",
    "cancel_all",
    "delivery_mode",
    "describe",
    "describe_lock",
    "describe_resolutions",
    "drive",
    "evaluate",
    "next_kind",
    "off_limits",
    "page_markers",
    "path_matches",
    "due_ui",
    "publish_at_start",
    "recover_integrations",
    "tags_problem",
    "reject",
    "restore_paused",
    "unblock",
    "take_run_lock",
    "TicketGit",
    "TicketRuns",
    "ticket_resolutions",
    "ticket_runs",
    "ticket_ui",
    "go_on",
]
