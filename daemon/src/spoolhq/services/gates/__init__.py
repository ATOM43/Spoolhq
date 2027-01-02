"""Gates: a project's install, format, lint, test and smoke commands, run in a worktree.

``run_gates`` runs them in order without a shell, in a scrubbed environment, with a
timeout that stops the whole process tree, streams each one's output to a capped log
and returns structured results with a trimmed excerpt and the failing test names.
``check_ui_shell`` (the UI's pages, from what the smoke command reported),
``check_file_sizes``, ``check_tests`` (the test guard, with the coverage total) and
``scan_secrets`` are the built-in gates the run loop adds after them.
``try_command`` runs one command once, for the app's **Test** button; ``check_start``
checks a long-running command keeps running (the template contract check).
``check_done_when`` maps "Done when" items naming a configured command to its gate.
``run_acceptance`` runs a ticket's acceptance cases (``cases.py``), starting the app on a
free port for HTTP cases and stopping everything it started (``tree.py``).
Each of these takes the ``Sandbox`` its commands run in (``sandbox.py``).
This package imports no other service. See ``docs/gates.md``.
"""

from spoolhq.services.gates.acceptance import acceptance_summary, run_acceptance
from spoolhq.services.gates.cases import (
    DEFAULT_ACCEPTANCE_DIR,
    STEP_REF,
    Case,
    CaseError,
    CaseFile,
    Declined,
    HttpCase,
    ItemAssertions,
    Resolved,
    case_path,
    dump_cases,
    load_cases,
    load_yaml,
    parse_case_file,
    parse_cases,
    written_by_spoolhq,
)
from spoolhq.services.gates.command import (
    SHELL_SYNTAX_ERROR,
    check_gate_command,
    command_refusal,
    exact_command,
    gate_env,
    split_args,
    split_command,
)
from spoolhq.services.gates.coverage import (
    DEFAULT_TOLERANCE,
    Coverage,
    CoverageState,
    read_total,
    stored_total,
)
from spoolhq.services.gates.detail import failure_detail, same_test
from spoolhq.services.gates.lint_output import problem_files
from spoolhq.services.gates.model import (
    ACCEPTANCE,
    BUG_PROOF,
    FORMAT,
    GATE_NAMES,
    GATE_OK,
    SMOKE,
    UI_SHELL,
    BugProof,
    DoneWhenCheck,
    FileChange,
    GateCheck,
    GateFailureData,
    GateName,
    GateResult,
    GateRun,
    GateStatus,
)
from spoolhq.services.gates.output import (
    build_excerpt,
    clean,
    excerpt_summary,
    first_failure,
    fit_excerpts,
    named_tests,
    split_lines,
)
from spoolhq.services.gates.runner import (
    DEFAULT_TIMEOUTS,
    GATE_ORDER,
    START_HOLD_S,
    check_done_when,
    check_start,
    gate_checked,
    run_gates,
    try_command,
)
from spoolhq.services.gates.rust_source import rust_tests
from spoolhq.services.gates.sandbox import (
    Bubblewrap,
    Sandbox,
    SandboxError,
    Unsandboxed,
    gate_cache,
)
from spoolhq.services.gates.secrets import (
    ASSIGNMENT,
    HIGH_ENTROPY,
    SECRET_SCAN,
    Secret,
    find_secrets,
    high_entropy_values,
    marker,
    redact,
    redact_data,
    redact_file,
    scan_secrets,
)
from spoolhq.services.gates.size import (
    DEFAULT_EXEMPT,
    DEFAULT_MAX_FILE_LINES,
    FILE_SIZE,
    check_file_sizes,
    count_lines,
    is_exempt,
    is_under,
)
from spoolhq.services.gates.testguard import (
    DEFAULT_TEST_PATHS,
    TEST_GUARD,
    check_tests,
)
from spoolhq.services.gates.ui_report import DuePage
from spoolhq.services.gates.ui_shell import NO_SPEC, DueUi, check_ui_shell

__all__ = [
    "ASSIGNMENT",
    "BUG_PROOF",
    "BugProof",
    "build_excerpt",
    "clean",
    "named_tests",
    "problem_files",
    "rust_tests",
    "Secret",
    "find_secrets",
    "ACCEPTANCE",
    "DEFAULT_ACCEPTANCE_DIR",
    "STEP_REF",
    "Case",
    "CaseError",
    "HttpCase",
    "ItemAssertions",
    "CaseFile",
    "Declined",
    "Resolved",
    "case_path",
    "command_refusal",
    "exact_command",
    "failure_detail",
    "FORMAT",
    "GATE_ORDER",
    "dump_cases",
    "load_cases",
    "load_yaml",
    "parse_case_file",
    "parse_cases",
    "acceptance_summary",
    "run_acceptance",
    "written_by_spoolhq",
    "DEFAULT_TEST_PATHS",
    "SECRET_SCAN",
    "TEST_GUARD",
    "Coverage",
    "CoverageState",
    "DEFAULT_TOLERANCE",
    "check_tests",
    "read_total",
    "same_test",
    "scan_secrets",
    "Bubblewrap",
    "Sandbox",
    "SandboxError",
    "Unsandboxed",
    "gate_cache",
    "HIGH_ENTROPY",
    "high_entropy_values",
    "marker",
    "redact",
    "redact_data",
    "redact_file",
    "stored_total",
    "DEFAULT_EXEMPT",
    "DEFAULT_MAX_FILE_LINES",
    "FILE_SIZE",
    "check_file_sizes",
    "count_lines",
    "is_exempt",
    "is_under",
    "DEFAULT_TIMEOUTS",
    "GATE_NAMES",
    "GATE_OK",
    "SMOKE",
    "UI_SHELL",
    "NO_SPEC",
    "DuePage",
    "DueUi",
    "check_ui_shell",
    "START_HOLD_S",
    "check_start",
    "SHELL_SYNTAX_ERROR",
    "DoneWhenCheck",
    "FileChange",
    "GateFailureData",
    "GateName",
    "GateResult",
    "GateCheck",
    "GateRun",
    "GateStatus",
    "check_done_when",
    "gate_checked",
    "check_gate_command",
    "excerpt_summary",
    "first_failure",
    "fit_excerpts",
    "gate_env",
    "run_gates",
    "split_args",
    "split_command",
    "split_lines",
    "try_command",
]
