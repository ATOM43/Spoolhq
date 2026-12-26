"""Runs: the record of every run and attempt of a workspace, and its event stream.

``state.db`` in ``<workspace>/.spoolhq/`` holds runs, attempts and append-only events
(``RunLog``); each attempt has a folder of files under ``<workspace>/runs/``; an
in-process ``EventBus`` fans committed events out to subscribers; and
``recover_interrupted`` closes runs a stopped daemon left active. The run loop that
drives these is ``services/runloop``. See ``docs/runs.md``.
"""

from spoolhq.services.runs.bus import EventBus, Subscription
from spoolhq.services.runs.coverage import (
    COVERAGE,
    MARK,
    MARK_BEFORE,
    CoverageMark,
    coverage_mark,
    has_merged,
    mark_after_reset,
    mark_move,
    mark_resets,
    mark_text,
    merged_totals,
    reset_mark,
    reset_text,
)
from spoolhq.services.runs.db import (
    SCHEMA_VERSION,
    RunLogError,
    format_ts,
    state_db_path,
    utc_now,
)
from spoolhq.services.runs.failures import (
    record_commands,
    record_failure,
    record_lock,
    record_repair,
)
from spoolhq.services.runs.files import (
    ARTIFACT_NAMES,
    ArtifactName,
    append_transcript,
    attempt_dir,
    attempt_files,
    write_artifact,
)
from spoolhq.services.runs.history import (
    EventPage,
    RunPage,
    RunStats,
    decode_cursor,
    encode_cursor,
    latest_plan_run,
    page_events,
    page_runs,
    ticket_events,
    ticket_ids,
)
from spoolhq.services.runs.journal import (
    Integration,
    IntegrationState,
    get_integration,
    last_integration,
    open_integrations,
    pull_request_integration,
    set_integration_state,
    start_integration,
    ticket_merge,
)
from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import (
    DRAFT_RUN_ID,
    PLAN_RUN_ID,
    REJECTED_BY_USER,
    TERMINAL_RUN_STATUSES,
    UNBLOCKED_BY_USER,
    Attempt,
    AttemptKind,
    AttemptStatus,
    Event,
    EventKind,
    Run,
    RunKind,
    RunStatus,
    Usage,
)
from spoolhq.services.runs.notes import record_run_note
from spoolhq.services.runs.policy import load_session, record_policy, save_session
from spoolhq.services.runs.prompts import record_prompt
from spoolhq.services.runs.pulls import open_pull_requests, set_pull_request
from spoolhq.services.runs.queue import (
    RUN_MODE,
    UNBLOCK_QUEUE,
    QueuedUnblock,
    leave_queue,
    queue_unblocks,
    queued_unblocks,
    run_mode,
)
from spoolhq.services.runs.recovery import INTERRUPTED_REASON, recover_interrupted
from spoolhq.services.runs.redaction import redact_attempt
from spoolhq.services.runs.registry import RunRegistry, WorkspaceRuns
from spoolhq.services.runs.rows import MAX_PAYLOAD_BYTES
from spoolhq.services.runs.totals import (
    Mark,
    TicketActivity,
    Totals,
    latest_phase,
    project_totals,
    ticket_activity,
)

__all__ = [
    "RUN_MODE",
    "UNBLOCK_QUEUE",
    "QueuedUnblock",
    "leave_queue",
    "queue_unblocks",
    "queued_unblocks",
    "run_mode",
    "latest_plan_run",
    "REJECTED_BY_USER",
    "UNBLOCKED_BY_USER",
    "Mark",
    "ticket_events",
    "COVERAGE",
    "MARK",
    "MARK_BEFORE",
    "CoverageMark",
    "coverage_mark",
    "has_merged",
    "mark_after_reset",
    "mark_move",
    "mark_resets",
    "mark_text",
    "merged_totals",
    "reset_mark",
    "reset_text",
    "EventPage",
    "page_events",
    "TicketActivity",
    "Totals",
    "latest_phase",
    "project_totals",
    "ticket_activity",
    "RunPage",
    "RunStats",
    "decode_cursor",
    "encode_cursor",
    "page_runs",
    "ticket_ids",
    "ARTIFACT_NAMES",
    "INTERRUPTED_REASON",
    "MAX_PAYLOAD_BYTES",
    "SCHEMA_VERSION",
    "TERMINAL_RUN_STATUSES",
    "ArtifactName",
    "Attempt",
    "AttemptKind",
    "AttemptStatus",
    "Event",
    "Integration",
    "IntegrationState",
    "EventBus",
    "EventKind",
    "DRAFT_RUN_ID",
    "PLAN_RUN_ID",
    "Run",
    "RunKind",
    "RunLog",
    "RunLogError",
    "RunRegistry",
    "RunStatus",
    "Subscription",
    "Usage",
    "WorkspaceRuns",
    "append_transcript",
    "attempt_dir",
    "attempt_files",
    "format_ts",
    "get_integration",
    "last_integration",
    "ticket_merge",
    "open_integrations",
    "open_pull_requests",
    "pull_request_integration",
    "record_policy",
    "load_session",
    "save_session",
    "redact_attempt",
    "record_failure",
    "record_prompt",
    "record_lock",
    "record_repair",
    "record_commands",
    "record_run_note",
    "recover_interrupted",
    "set_pull_request",
    "set_integration_state",
    "start_integration",
    "state_db_path",
    "utc_now",
    "write_artifact",
]
