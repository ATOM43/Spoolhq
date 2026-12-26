"""The commands an attempt's agent ran that failed, and those it was genuinely denied (T98).

A denial is only what a backend reports in a structured field (Claude Code's
``permission_denied`` message and its result's ``permission_denials``; the Agent SDK's
``PreToolUse`` hook). A failure is a shell call whose result came back as an error, with
the exit code when the backend reports one in a field. No output text is read to decide
which is which: a command that failed is a failure, whatever it printed.

An interrupted command (T75) is one that exited above 128, the shell's code for a process
ended by a signal (130 is Ctrl-C), kept apart from the failures: it didn't finish, so it
has no result. Its duration is SpoolHQ's own clock, from its start event to its result.
SpoolHQ runs no command timer of its own; the agent or the backend sent the signal.
"""

from collections.abc import Sequence
from typing import Any

from spoolhq.services.context import cap_command_output
from spoolhq.services.runloop.failures import target
from spoolhq.services.runloop.offline import offline_warning, runs_command
from spoolhq.services.runs import Attempt, EventKind, RunLog

SHELL_TOOLS = frozenset({"Bash", "command_execution"})
"""Claude Code's and the Agent SDK's shell tool, and Codex's command item."""
MAX_FAILED = 10
"""The most failed commands kept, the latest ones."""
SIGNAL_EXIT = 128
"""An exit code above this is 128 plus the signal that ended the process."""


def interrupted(exit_code: int | None) -> bool:
    """Whether a command was ended by a signal, from its exit code alone."""
    return exit_code is not None and exit_code > SIGNAL_EXIT


def agent_commands(run_log: RunLog, attempt: Attempt, checks: Sequence[str] = ()) -> dict[str, Any]:
    """``{"failed": [{"command", "exit_code", "output"}], "interrupted": [{"command",
    "exit_code", "duration_s"}], "denied": [command]}``: each command once, latest last, in
    one list only; a denied call is never counted as failed too. With ``warnings`` when one
    of ``checks``, the project's lint and test commands, ran and never found its packages
    (T128)."""
    ran: list[tuple[str, bool]] = []
    calls: dict[str, str] = {}
    denied: dict[str, None] = {}
    denied_inputs: set[str] = set()
    failed: dict[str, tuple[str, dict[str, Any]]] = {}
    stopped: dict[str, tuple[str, dict[str, Any]]] = {}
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
        elif event.kind is EventKind.AGENT_TOOL_RESULT:
            call = calls.get(str(payload.get("id", "")))
            if call is None:
                continue
            ran.append((call, bool(payload.get("missing_package"))))
            if not payload.get("is_error"):
                continue
            command = target(call)
            raw = payload.get("exit_code")
            code = raw if isinstance(raw, int) and not isinstance(raw, bool) else None
            failed.pop(command, None)  # keep the latest run of each command, in order
            stopped.pop(command, None)
            if interrupted(code):
                duration = payload.get("duration_s")
                seconds = duration if isinstance(duration, int | float) else None
                entry = {"command": command, "exit_code": code, "duration_s": seconds}
                stopped[command] = (call, entry)
                continue
            output = cap_command_output(str(payload.get("text", "")))
            failed[command] = (call, {"command": command, "exit_code": code, "output": output})

    def kept(found: dict[str, tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
        return [entry for call, entry in found.values() if call not in denied_inputs]

    warnings = []
    for check in dict.fromkeys(checks):
        found = [m for c, m in ran if c not in denied_inputs and runs_command(target(c), check)]
        if found and all(found):
            warnings.append(offline_warning(check))
    return {
        **({"warnings": warnings} if warnings else {}),
        "failed": kept(failed)[-MAX_FAILED:],
        "interrupted": kept(stopped)[-MAX_FAILED:],
        "denied": list(denied),
    }
