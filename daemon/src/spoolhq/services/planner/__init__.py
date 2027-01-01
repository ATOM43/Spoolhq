"""Planner: from a project's spec to draft tickets the user reviews and approves.

``generate_plan()`` runs a read-only agent (Read, Glob, Grep) in the project's
repository with ``CONTEXT.md``, an optional template description and the tickets that
must be kept; its ``<plan>`` block is validated in code and written as ``draft`` ticket
files. ``approve_plan()`` commits the UI spec and moves every draft to ``ready``; nothing
runs before that.
``plan_overview()`` is the plan's state, size and problems for the Tickets tab.
``collect_evidence()`` gathers the concrete values criteria can be anchored to.
``draft_tickets()`` drafts 1 to 3 tickets from a short request and writes nothing.
``author_ui_spec()`` writes the plan's UI spec before the planner runs, read-only too.
``author_cases()`` turns one ticket's "Done when" items into acceptance cases.
This package may import ``services.agents``, ``services.context``, ``services.gates``,
``services.git``, ``services.projects``, ``services.scheduler``, ``services.stack``,
``services.tickets`` and ``services.uispec``. See
``docs/planner.md``.
"""

from spoolhq.services.planner.acceptance import Authored, author_cases, check_answer
from spoolhq.services.planner.approval import approve_plan
from spoolhq.services.planner.asking import Answer, Unreadable, ask, read_block
from spoolhq.services.planner.case_rules import Refusal, case_refusal
from spoolhq.services.planner.checks import check_problems, declared_gates, unvalidated_warning
from spoolhq.services.planner.describe import (
    BUILT,
    DescribeResult,
    Description,
    describe_project,
    description_text,
    parse_description,
    plain,
)
from spoolhq.services.planner.discarding import (
    Drafts,
    FeatureDetail,
    and_list,
    check_discardable,
    discard_feature,
    feature_detail,
)
from spoolhq.services.planner.draft import (
    REQUEST_MAX,
    UNREADABLE,
    Draft,
    DraftResult,
    check_drafts,
    draft_tickets,
    parse_drafts,
)
from spoolhq.services.planner.draft_warnings import draft_warnings
from spoolhq.services.planner.features import (
    Feature,
    FeatureListing,
    add_feature,
    brief_problems,
    check_editable,
    edit_feature,
    feature_task,
    get_feature,
    is_first_plan,
    list_features,
)
from spoolhq.services.planner.model import (
    MAX_ESTIMATE_H,
    MIN_ESTIMATE_H,
    TITLE_MAX,
    InvalidPlan,
    PlanInvalid,
    PlannedTicket,
    PlannerError,
    PlanOutput,
    PlanResult,
    clean_title,
    one_line,
)
from spoolhq.services.planner.overview import PlanOverview, PlanState, generated_at, plan_overview
from spoolhq.services.planner.planner import PLANNER_MAX_TURNS, generate_plan, read_spec
from spoolhq.services.planner.prompt import (
    DRAFT_TEMPLATE,
    PLANNER_TEMPLATE,
    render_audit_prompt,
    render_draft_prompt,
    render_planner_prompt,
)
from spoolhq.services.planner.screens import builds_screens
from spoolhq.services.planner.store import (
    PLAN_FILE,
    Existing,
    WaitingStack,
    Written,
    load_existing,
    plan_problems,
    render_draft,
    waiting_stack,
    write_plan,
)
from spoolhq.services.planner.ui_before import check_no_links, keep_aside
from spoolhq.services.planner.ui_claims import UI_SPEC_FILE
from spoolhq.services.planner.ui_commit import UiCommit, check_ui
from spoolhq.services.planner.ui_images import (
    ImageAbout,
    UiImageError,
    UiImages,
    add_ui_image,
    describe_ui_image,
    list_ui_images,
    remove_ui_image,
)
from spoolhq.services.planner.ui_present import (
    PresentUi,
    UiWork,
    committed_spec,
    present_ui,
)
from spoolhq.services.planner.ui_screens import screens_for, ui_screens
from spoolhq.services.planner.ui_spec import (
    UiSpecResult,
    author_ui_spec,
    design_policy,
)
from spoolhq.services.planner.ui_spec_view import (
    UiSpecView,
    read_ui_spec,
    screen_text,
    without_heading,
)
from spoolhq.services.planner.validate import CheckedPlan, check_plan, next_id, parse_plan

__all__ = [
    "Answer",
    "ask",
    "plain",
    "read_block",
    "render_audit_prompt",
    "Drafts",
    "FeatureDetail",
    "and_list",
    "check_discardable",
    "check_editable",
    "discard_feature",
    "feature_detail",
    "Feature",
    "FeatureListing",
    "add_feature",
    "brief_problems",
    "edit_feature",
    "feature_task",
    "get_feature",
    "is_first_plan",
    "list_features",
    "UI_SPEC_FILE",
    "check_no_links",
    "keep_aside",
    "UiCommit",
    "ImageAbout",
    "UiImageError",
    "UiImages",
    "add_ui_image",
    "describe_ui_image",
    "list_ui_images",
    "remove_ui_image",
    "generated_at",
    "UiSpecResult",
    "check_ui",
    "PresentUi",
    "UiWork",
    "builds_screens",
    "committed_spec",
    "present_ui",
    "screens_for",
    "ui_screens",
    "UiSpecView",
    "read_ui_spec",
    "screen_text",
    "without_heading",
    "author_ui_spec",
    "design_policy",
    "Authored",
    "author_cases",
    "check_answer",
    "Refusal",
    "case_refusal",
    "DRAFT_TEMPLATE",
    "REQUEST_MAX",
    "UNREADABLE",
    "Draft",
    "DraftResult",
    "Unreadable",
    "BUILT",
    "DescribeResult",
    "Description",
    "describe_project",
    "description_text",
    "parse_description",
    "check_drafts",
    "draft_tickets",
    "draft_warnings",
    "parse_drafts",
    "render_draft_prompt",
    "MAX_ESTIMATE_H",
    "MIN_ESTIMATE_H",
    "PLANNER_MAX_TURNS",
    "PLANNER_TEMPLATE",
    "PLAN_FILE",
    "TITLE_MAX",
    "CheckedPlan",
    "Existing",
    "InvalidPlan",
    "PlanInvalid",
    "PlanOutput",
    "PlanOverview",
    "PlanState",
    "PlanResult",
    "PlannedTicket",
    "PlannerError",
    "approve_plan",
    "check_plan",
    "clean_title",
    "generate_plan",
    "load_existing",
    "next_id",
    "one_line",
    "parse_plan",
    "plan_overview",
    "plan_problems",
    "check_problems",
    "declared_gates",
    "unvalidated_warning",
    "read_spec",
    "render_draft",
    "render_planner_prompt",
    "WaitingStack",
    "waiting_stack",
    "Written",
    "write_plan",
]
