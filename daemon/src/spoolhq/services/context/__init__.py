"""Context: the prompt an agent starts with.

``build_implementer_prompt`` renders the implementer's prompt (the ticket, the relevant
part of the spec, the repository's notes and, on a retry, what went wrong) from a
sandboxed Jinja2 template, within a character budget. The run note the agent hands
back is read by ``services/notes``. This package imports no other service package;
callers pass plain values in. See ``docs/context.md``.
"""

from spoolhq.core.agent_policy import READ_ONLY_GIT
from spoolhq.core.prompt_text import escape_closing_tag
from spoolhq.services.context.budget import (
    Trimmed,
    cap_command_output,
    keep_connected,
    keep_head,
)
from spoolhq.services.context.decisions import read_repo_docs
from spoolhq.services.context.errors import (
    ContextBudgetError,
    ContextError,
    PromptTemplateError,
)
from spoolhq.services.context.model import (
    ATTEMPT_KINDS,
    DEFAULT_CODE_MAP_CHARS,
    DEFAULT_MAX_CHARS,
    ContextInputs,
    DependencyView,
    FailedCommand,
    FailingChanges,
    GateFailure,
    InterruptedCommand,
    PageMarkers,
    PreviousAttempt,
    ProductNote,
    RenderedPrompt,
    RepoDocs,
    ReviewNote,
    SetupView,
    TicketView,
    UiView,
)
from spoolhq.services.context.product import PlanTicket, ProductView, product_blocks
from spoolhq.services.context.render import (
    IMPLEMENTER_TEMPLATE,
    build_implementer_prompt,
    normalize_newlines,
    product_vars,
    render_template,
    spec_block,
    template_text,
)
from spoolhq.services.context.ui import ui_block

__all__ = [
    "cap_command_output",
    "ATTEMPT_KINDS",
    "DEFAULT_CODE_MAP_CHARS",
    "DEFAULT_MAX_CHARS",
    "IMPLEMENTER_TEMPLATE",
    "READ_ONLY_GIT",
    "ContextBudgetError",
    "ContextError",
    "ContextInputs",
    "DependencyView",
    "FailedCommand",
    "FailingChanges",
    "InterruptedCommand",
    "GateFailure",
    "PlanTicket",
    "PageMarkers",
    "PreviousAttempt",
    "ProductNote",
    "ProductView",
    "PromptTemplateError",
    "RenderedPrompt",
    "RepoDocs",
    "ReviewNote",
    "SetupView",
    "TicketView",
    "Trimmed",
    "UiView",
    "build_implementer_prompt",
    "escape_closing_tag",
    "keep_connected",
    "keep_head",
    "product_blocks",
    "normalize_newlines",
    "product_vars",
    "read_repo_docs",
    "render_template",
    "spec_block",
    "template_text",
    "ui_block",
]
