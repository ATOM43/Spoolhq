"""The commands an attempt's agent ran that failed, and those it was genuinely denied (T98).

A denial is only what a backend reports in a structured field (Claude Code's
``permission_denied`` message and its result's ``permission_denials``; the Agent SDK's
``PreToolUse`` hook). A failure is a shell call whose result came back as an error, with
the exit code when the backend reports one in a field. No output text is read to decide
which is which: a command that failed is a failure, whatever it printed.
"""

from typing import Any

from spoolhq.services.context import cap_command_output
from spoolhq.services.runloop.failures import target
from spoolhq.services.runs import Attempt, EventKind, RunLog

SHELL_TOOLS = frozenset({"Bash", "command_execution"})
"""Claude Code's and the Agent SDK's shell tool, and Codex's command item."""
MAX_FAILED = 10
"""The most failed commands kept, the latest ones."""


def agent_commands(run_log: RunLog, attempt: Attempt) -> dict[str, Any]:
    """``{"failed": [{"command", "exit_code", "output"}], "denied": [command]}``: each
    command once, latest last; a denied call is never counted as failed too."""
    calls: dict[str, str] = {}
    denied: dict[str, None] = {}
    denied_inputs: set[str] = set()
    failed: dict[str, tuple[str, dict[str, Any]]] = {}
    for event in run_log.events_since(0, run_id=attempt.run_id, limit=100_000):
        if event.attempt_id != attempt.id:
            continue
        payload = event.payload
        if event.kind is EventKind.AGENT_TOOL_CALL and payload.get("name") in SHELL_TOOLS:
            calls[str(payload.get("id", ""))] = str(payload.get("input_summary", ""))
        elif event.kind is EventKind.AGENT_DENIED:
            summary = str(payload.get("input_summary", ""))
            denied_inputs.add(summary)
            denied[target(summary)] = None
        elif event.kind is EventKind.AGENT_TOOL_RESULT and payload.get("is_error"):
            call = calls.get(str(payload.get("id", "")))
            if call is None:
                continue
            command = target(call)
            code = payload.get("exit_code")
            failed.pop(command, None)  # keep the latest run of each command, in order
            failed[command] = (
                call,
                {
                    "command": command,
                    "exit_code": code if isinstance(code, int) else None,
                    "output": cap_command_output(str(payload.get("text", ""))),
                },
            )
    kept = [entry for call, entry in failed.values() if call not in denied_inputs]
    return {"failed": kept[-MAX_FAILED:], "denied": list(denied)}
