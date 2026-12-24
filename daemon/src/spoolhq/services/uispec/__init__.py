"""The UI spec: one Markdown file with the shared UI rules and one section per screen.

``parse_ui_spec`` reads and checks it, ``check_references`` compares it with the images
that exist, and ``select`` cuts out what one ticket needs. Pure text in, text out: no
files, no git, no agent, and no other service package. See ``docs/ui-spec.md``.
"""

from spoolhq.services.uispec.model import (
    CODES,
    MAX_SCREEN_CHARS,
    MAX_SCREENS,
    MAX_SHARED_CHARS,
    ParsedUiSpec,
    Problem,
    Reference,
    Screen,
    Section,
    UiSpec,
    UnknownScreenError,
)
from spoolhq.services.uispec.parse import parse_ui_spec
from spoolhq.services.uispec.select import check_references, select, shared_text

__all__ = [
    "CODES",
    "MAX_SCREENS",
    "MAX_SCREEN_CHARS",
    "MAX_SHARED_CHARS",
    "ParsedUiSpec",
    "Problem",
    "Reference",
    "Screen",
    "Section",
    "UiSpec",
    "UnknownScreenError",
    "check_references",
    "parse_ui_spec",
    "select",
    "shared_text",
]
