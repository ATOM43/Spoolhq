"""Claude Code's ``stream-json`` output turned into events and a ``RunResult``.

``ClaudeStreamParser`` is pure and deterministic: it only looks at the messages it is
fed, in order. The real adapter (``claude_cli.py``) and the fake runner (``fake.py``)
both use it, so recorded transcripts exercise exactly the code real runs go through.
"""

import json
import logging
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from spoolhq.core.tokens import weighted_tokens
from spoolhq.services.agents.model import (
    AgentEvent,
    Billing,
    FileEdit,
    Message,
    Outcome,
    PermissionDenied,
    RateLimit,
    RunResult,
    Started,
    ToolCall,
    ToolResult,
    Usage,
)

logger = logging.getLogger(__name__)

BACKEND_NAME = "claude-code-cli"
CLAUDE_TOOLS: tuple[str, ...] = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")
"""The built-in tools a Claude Code agent gets (``--tools``)."""
FILE_TOOLS: tuple[str, ...] = ("Read", "Edit", "Write", "Glob", "Grep")
"""The tools approved as a whole (``--allowedTools``); Bash only through command rules."""
READ_ONLY_TOOLS: tuple[str, ...] = ("Read", "Glob", "Grep")
"""The only tools a read-only agent (the reviewer) gets, all approved as a whole."""
EXPECTED_PERMISSION_MODES = frozenset({"dontAsk"})
# Tools that must never show up, even if a future default slipped them in.
FORBIDDEN_TOOLS = frozenset({"WebFetch", "WebSearch"})
EDIT_TOOL_PATH_KEYS = {
    "Edit": "file_path",
    "Write": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
}
KNOWN_TYPES = frozenset({"system", "assistant", "user", "result", "rate_limit_event"})
# Partial-message chunks; only sent with --include-partial-messages, and never needed.
IGNORED_TYPES = frozenset({"stream_event"})
SUMMARY_LIMIT = 2000
RESULT_LIMIT = 16_000
"""Room for the longest run note (T45) at the end of the final message."""
MICRO = Decimal(1_000_000)
# "Claude AI usage limit reached|1792310400": the epoch is the reset time.
USAGE_LIMIT_RE = re.compile(r"usage limit[^|]*(?:\|\s*(\d+))?", re.IGNORECASE)
MODEL_SETTING = f"agents.backends.{BACKEND_NAME}.model"
# errorCodes meaning this account may not use the model at all, so waiting won't help.
# Add a code only once it is seen and understood: an unknown one still pauses (T81).
ENTITLEMENT_CODES = frozenset({"credits_required"})
# The result's structured error fields for a provider overload (T91): the API body's
# error.type, or Anthropic's overloaded status when the body had no type.
OVERLOADED_TYPE = "overloaded_error"
OVERLOADED_STATUS = 529


class PolicyViolation(Exception):
    """Claude Code did not start with the policy SpoolHQ asked for."""


def summarize(value: Any, limit: int = SUMMARY_LIMIT) -> str:
    """``value`` as compact JSON, cut to ``limit`` characters."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return text[:limit]


def keep_end(text: str, limit: int = RESULT_LIMIT) -> str:
    """The last ``limit`` characters, where the agent's ``<run-note>`` is."""
    if len(text) <= limit:
        return text
    return f"[… {len(text) - limit:,} characters cut …]\n{text[-limit:]}"


def epoch_to_datetime(value: Any) -> datetime | None:
    """A Unix timestamp (seconds, or milliseconds if it is that large) in UTC."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        seconds = float(value)
        if seconds > 1e11:  # milliseconds
            seconds /= 1000
        return datetime.fromtimestamp(seconds, UTC)
    except (ValueError, OverflowError, OSError):
        return None


def usd_to_micro(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        amount = Decimal(str(value)) * MICRO
        return int(amount.to_integral_value(rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _usage_counts(usage: Any) -> tuple[int, int, int, int]:
    """(input, output, cache read, cache creation) from a ``usage`` object."""
    if not isinstance(usage, Mapping):
        return (0, 0, 0, 0)
    return (
        _int(usage.get("input_tokens")),
        _int(usage.get("output_tokens")),
        _int(usage.get("cache_read_input_tokens")),
        _int(usage.get("cache_creation_input_tokens")),
    )


def _lines(value: Any) -> int:
    return len(value.splitlines()) if isinstance(value, str) else 0


def line_counts(tool_input: Any) -> tuple[int | None, int | None]:
    """``(added, removed)`` lines of an Edit, MultiEdit or Write input; None if unknown."""
    if not isinstance(tool_input, Mapping):
        return None, None
    if "content" in tool_input:  # Write: what it replaced isn't in the input
        return _lines(tool_input["content"]), None
    edits = tool_input.get("edits")
    pairs = edits if isinstance(edits, list) else [tool_input]
    pairs = [edit for edit in pairs if isinstance(edit, Mapping) and "new_string" in edit]
    if not pairs:
        return None, None
    return (
        sum(_lines(edit.get("new_string")) for edit in pairs),
        sum(_lines(edit.get("old_string")) for edit in pairs),
    )


def result_text(content: Any) -> str:
    """A ``tool_result`` block's content as text (a string, or its text parts)."""
    if isinstance(content, str):
        return content
    parts = content if isinstance(content, list) else []
    return "\n".join(
        str(part["text"])
        for part in parts
        if isinstance(part, Mapping) and part.get("type") == "text" and "text" in part
    )


def _blocks(message: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    inner = message.get("message")
    content = inner.get("content") if isinstance(inner, Mapping) else None
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, Mapping)]


class ClaudeStreamParser:
    """Feed it each stream message with ``feed``, then call ``finish`` once.

    ``feed`` returns the events for that message and raises PolicyViolation when the
    ``system``/``init`` message shows tools or a permission mode SpoolHQ didn't ask
    for, or when the agent acts before any ``init``.
    """

    def __init__(
        self,
        worktree: Path,
        *,
        billing: Billing,
        requested_tools: Iterable[str] = CLAUDE_TOOLS,
        exact_tools: bool = False,
        permission_modes: Iterable[str] = EXPECTED_PERMISSION_MODES,
        backend: str = BACKEND_NAME,
        backend_version: str = "",
    ) -> None:
        self._root = worktree.resolve()
        self._billing = billing
        self._requested = frozenset(requested_tools)
        self._exact_tools = exact_tools
        self._modes = frozenset(permission_modes)
        self._backend = backend
        self.backend_version = backend_version
        self.model = ""
        self._initialised = False
        self._usage: dict[str, tuple[int, int, int, int]] = {}
        self._tool_inputs: dict[str, Any] = {}
        self._pending_edits: dict[str, str] = {}
        self._files: set[str] = set()
        self._denials: list[PermissionDenied] = []
        self._denied_ids: set[str] = set()
        self._limit_seen = False
        # True while a usage-limit signal is the latest thing the stream said.
        self._limit_last = False
        self._refused: str | None = None
        self._reset_at: datetime | None = None
        self._result: Mapping[str, Any] | None = None
        self.unknown_events = 0

    # --- totals ---------------------------------------------------------------------

    @property
    def input_tokens(self) -> int:
        return sum(i + cr + cc for i, _, cr, cc in self._usage.values())

    @property
    def output_tokens(self) -> int:
        return sum(o for _, o, _, _ in self._usage.values())

    @property
    def cache_read_tokens(self) -> int:
        return sum(cr for _, _, cr, _ in self._usage.values())

    @property
    def weighted_tokens(self) -> int:
        """Weighted tokens so far (cache reads count a tenth), for the token budget."""
        return weighted_tokens(self.input_tokens, self.output_tokens, self.cache_read_tokens)

    @property
    def root(self) -> Path:
        """The worktree, resolved."""
        return self._root

    @property
    def has_result(self) -> bool:
        return self._result is not None

    # --- feeding --------------------------------------------------------------------

    def feed(self, message: Mapping[str, Any]) -> list[AgentEvent]:
        kind = message.get("type")
        if kind in IGNORED_TYPES:
            return []
        self._limit_last = False
        if kind not in KNOWN_TYPES:
            self.unknown_events += 1
            return []
        if kind == "system":
            return self._system(message)
        if kind == "rate_limit_event":
            return self._rate_limit(message)
        if not self._initialised:
            raise PolicyViolation(f"Claude Code sent {kind!r} before its init message")
        if kind == "assistant":
            return self._assistant(message)
        if kind == "user":
            return self._user(message)
        return self._result_message(message)

    def _system(self, message: Mapping[str, Any]) -> list[AgentEvent]:
        subtype = message.get("subtype")
        if subtype == "init":
            return [self._init(message)]
        if subtype == "permission_denied":
            tool_use_id = str(message.get("tool_use_id", ""))
            reason = message.get("decision_reason") or message.get("message") or "denied"
            return self.deny(str(message.get("tool_name", "")), tool_use_id, None, str(reason))
        if subtype == "api_retry" and message.get("error") == "rate_limit":
            return [RateLimit(status="retrying", reset_at=None)]
        return []

    def _init(self, message: Mapping[str, Any]) -> Started:
        raw_tools = message.get("tools")
        tools = tuple(str(tool) for tool in raw_tools) if isinstance(raw_tools, list) else ()
        unexpected = sorted(
            tool
            for tool in tools
            if tool not in self._requested or tool in FORBIDDEN_TOOLS or tool.startswith("mcp__")
        )
        if unexpected:
            raise PolicyViolation(f"init lists tools that were not requested: {unexpected}")
        missing = sorted(self._requested - set(tools))
        if self._exact_tools and missing:
            raise PolicyViolation(f"init is missing requested tools: {missing}")
        mode = message.get("permissionMode")
        if mode not in self._modes:
            expected = " or ".join(sorted(self._modes))
            raise PolicyViolation(f"init reports permission mode {mode!r}, expected {expected}")
        self._initialised = True
        self.model = str(message.get("model", ""))
        version = message.get("claude_code_version")
        if isinstance(version, str) and version:
            self.backend_version = version
        return Started(model=self.model, tools=tools, backend_version=self.backend_version)

    def _rate_limit(self, message: Mapping[str, Any]) -> list[AgentEvent]:
        info = message.get("rate_limit_info")
        info = info if isinstance(info, Mapping) else {}
        status = str(info.get("status", ""))
        reset_at = epoch_to_datetime(info.get("resetsAt"))
        code = info.get("errorCode")
        if status == "rejected" and code in ENTITLEMENT_CODES:
            self._refused = str(code)
        elif status == "rejected":
            if code:  # fail toward pausing, as before codes existed
                logger.warning("unknown rate-limit errorCode %r; treated as a usage limit", code)
            self._limit_seen = self._limit_last = True
            self._reset_at = reset_at or self._reset_at
        return [RateLimit(status=status, reset_at=reset_at)]

    def _assistant(self, message: Mapping[str, Any]) -> list[AgentEvent]:
        events: list[AgentEvent] = []
        inner = message.get("message")
        inner = inner if isinstance(inner, Mapping) else {}
        if "rate_limit" in (message.get("error"), inner.get("error")):
            self._limit_seen = self._limit_last = True
        message_id = inner.get("id")
        key = str(message_id) if message_id else f"#{len(self._usage)}"
        counts = _usage_counts(inner.get("usage"))
        if key not in self._usage:
            self._usage[key] = counts
            if any(counts):
                events.append(Usage(*counts))
        else:
            # The same message again (one per content block): count it once, keeping
            # the larger figures if it was updated.
            seen = self._usage[key]
            self._usage[key] = (
                max(seen[0], counts[0]),
                max(seen[1], counts[1]),
                max(seen[2], counts[2]),
                max(seen[3], counts[3]),
            )
        for block in _blocks(message):
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                events.append(Message(text=block["text"]))
            elif block.get("type") == "tool_use":
                events.append(self._tool_use(block))
        return events

    def _tool_use(self, block: Mapping[str, Any]) -> ToolCall:
        tool_id = str(block.get("id", ""))
        name = str(block.get("name", ""))
        tool_input = block.get("input")
        self._tool_inputs[tool_id] = tool_input
        path_key = EDIT_TOOL_PATH_KEYS.get(name)
        if path_key is not None and isinstance(tool_input, Mapping):
            raw_path = tool_input.get(path_key)
            if isinstance(raw_path, str) and raw_path:
                relative = self.relative_path(raw_path)
                if relative is None:
                    logger.warning(
                        "agent file edit outside the worktree: %s %s",
                        name,
                        raw_path,
                        extra={"tool": name, "path": raw_path, "worktree": str(self._root)},
                    )
                else:
                    self._pending_edits[tool_id] = relative
        return ToolCall(id=tool_id, name=name, input_summary=summarize(tool_input))

    def relative_path(self, raw_path: str) -> str | None:
        """``raw_path`` relative to the worktree (``/``-separated), or None if outside."""
        path = Path(raw_path)
        if not path.is_absolute():
            path = self._root / path
        resolved = path.resolve()
        if resolved == self._root or not resolved.is_relative_to(self._root):
            return None
        return resolved.relative_to(self._root).as_posix()

    def _user(self, message: Mapping[str, Any]) -> list[AgentEvent]:
        events: list[AgentEvent] = []
        for block in _blocks(message):
            if block.get("type") != "tool_result":
                continue
            tool_id = str(block.get("tool_use_id", ""))
            failed = bool(block.get("is_error"))
            events.append(ToolResult(tool_id, result_text(block.get("content")), failed))
            relative = self._pending_edits.pop(tool_id, None)
            if relative is not None and not failed:
                self._files.add(relative)
                added, removed = line_counts(self._tool_inputs.get(tool_id))
                events.append(FileEdit(path=relative, added=added, removed=removed))
        return events

    def deny(self, tool: str, tool_use_id: str, tool_input: Any, reason: str) -> list[AgentEvent]:
        """Record a refused tool call (once per id): a PermissionDenied event and a warning."""
        if tool_use_id and tool_use_id in self._denied_ids:
            return []
        self._denied_ids.add(tool_use_id)
        self._pending_edits.pop(tool_use_id, None)
        if tool_input is None:
            tool_input = self._tool_inputs.get(tool_use_id)
        input_summary = summarize(tool_input) if tool_input is not None else ""
        denial = PermissionDenied(tool=tool, input_summary=input_summary, reason=reason)
        self._denials.append(denial)
        logger.warning(
            "agent permission denied: %s %s",
            tool,
            input_summary,
            extra={"tool": tool, "input_summary": input_summary, "reason": reason},
        )
        return [denial]

    def _result_message(self, message: Mapping[str, Any]) -> list[AgentEvent]:
        self._result = message
        events: list[AgentEvent] = []
        denials = message.get("permission_denials")
        for denial in denials if isinstance(denials, list) else []:
            if isinstance(denial, Mapping):
                events += self.deny(
                    str(denial.get("tool_name", "")),
                    str(denial.get("tool_use_id", "")),
                    denial.get("tool_input"),
                    "denied by the permission policy",
                )
        return events

    # --- the result -----------------------------------------------------------------

    def _outcome(self) -> tuple[Outcome, str | None]:
        result = self._result
        subtype = result.get("subtype") if result is not None else None
        if result is not None and subtype == "success" and not result.get("is_error"):
            return Outcome.COMPLETED, None
        if self._refused is not None:
            model = self.model or "its default model"
            detail = f": {self._error_text(result)}" if result is not None else ""
            return Outcome.ERROR, (
                f"Claude Code refused the model {model} ({self._refused}){detail}. This "
                f"account cannot use it; set {MODEL_SETTING} (or the role's model) in "
                "project.yaml to a model it can use"
            )
        if result is None:
            if self._limit_last:  # the stream ended on the limit, so it is the cause
                return Outcome.USAGE_LIMITED, None
            return Outcome.ERROR, "Claude Code ended without a result"
        if subtype == "error_max_turns":
            return Outcome.MAX_TURNS, None
        if subtype == "error_max_budget_usd":
            return Outcome.BUDGET_EXHAUSTED, None
        text = self._error_text(result)
        match = USAGE_LIMIT_RE.search(text)
        if match is not None:
            if match.group(1):
                self._reset_at = epoch_to_datetime(match.group(1)) or self._reset_at
            return Outcome.USAGE_LIMITED, None
        if self._limit_seen and result.get("api_error_status") == 429:
            return Outcome.USAGE_LIMITED, None
        if (
            result.get("api_error_type") == OVERLOADED_TYPE
            or result.get("api_error_status") == OVERLOADED_STATUS
        ):
            return Outcome.OVERLOADED, text
        return Outcome.ERROR, text

    @staticmethod
    def _error_text(result: Mapping[str, Any]) -> str:
        errors = result.get("errors")
        if isinstance(errors, list) and errors:
            return "; ".join(str(error) for error in errors)
        text = result.get("result")
        if isinstance(text, str) and text:
            return text
        return str(result.get("terminal_reason") or result.get("subtype") or "unknown error")

    def finish(self, outcome: Outcome | None = None, error: str | None = None) -> RunResult:
        """The run's result; ``outcome`` (and ``error``) override what the stream says."""
        if outcome is None:
            outcome, error = self._outcome()
        result = self._result or {}
        input_tokens, output_tokens = self.input_tokens, self.output_tokens
        cache_read_tokens = self.cache_read_tokens
        if isinstance(result.get("usage"), Mapping):
            i, o, cr, cc = _usage_counts(result["usage"])
            input_tokens, output_tokens, cache_read_tokens = i + cr + cc, o, cr
        cost = usd_to_micro(result.get("total_cost_usd")) if self._billing == "api" else None
        turns = result.get("num_turns")
        summary = result.get("result")
        return RunResult(
            outcome=outcome,
            summary=keep_end(summary) if isinstance(summary, str) else "",
            files_changed=tuple(sorted(self._files)),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_micro_usd=cost,
            reset_at=self._reset_at if outcome is Outcome.USAGE_LIMITED else None,
            denials=tuple(self._denials),
            num_turns=_int(turns) if turns is not None else len(self._usage),
            backend=self._backend,
            backend_version=self.backend_version,
            model=self.model,
            error=error,
            debug={"unknown_events": self.unknown_events},
            cache_read_tokens=cache_read_tokens,
        )
