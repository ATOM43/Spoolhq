"""The UI spec: one Markdown file with the shared UI rules and one section per screen.

``parse_ui_spec`` reads and checks it, ``check_references`` compares it with the images
that exist, ``check_sources`` and ``check_routes`` compare its claims about the code with
what the caller found there, ``compare_specs`` lists what changed since the last one, and
``select`` cuts out what one ticket needs, and ``split_spec`` and ``join_spec`` turn a spec
into the files that approval commits and back. ``merge_spec`` puts a feature's answer into
the spec that is there. Pure text in, text out: no files, no git, no
agent, and no other service package. See ``docs/ui-spec.md``.
"""

from spoolhq.services.uispec.claims import check_routes, check_sources, fixed_part, route_parts
from spoolhq.services.uispec.compare import Change, compare_specs, covered
from spoolhq.services.uispec.files import (
    SCREENS_DIR,
    SPEC_FILE,
    is_ours,
    join_spec,
    keep_unchanged,
    screen_file,
    split_spec,
)
from spoolhq.services.uispec.merge import Merged, changed_parts, merge_spec, narrowed, section_ids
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
    Shell,
    Source,
    Status,
    UiSpec,
    UnknownScreenError,
    quote,
)
from spoolhq.services.uispec.parse import parse_ui_spec
from spoolhq.services.uispec.select import check_references, select, shared_text

__all__ = [
    "CODES",
    "Change",
    "MAX_SCREENS",
    "MAX_SCREEN_CHARS",
    "MAX_SHARED_CHARS",
    "Merged",
    "ParsedUiSpec",
    "Problem",
    "Reference",
    "SCREENS_DIR",
    "SPEC_FILE",
    "Screen",
    "Section",
    "Shell",
    "Source",
    "Status",
    "UiSpec",
    "UnknownScreenError",
    "check_references",
    "check_routes",
    "check_sources",
    "changed_parts",
    "compare_specs",
    "covered",
    "fixed_part",
    "is_ours",
    "join_spec",
    "keep_unchanged",
    "merge_spec",
    "narrowed",
    "parse_ui_spec",
    "quote",
    "route_parts",
    "screen_file",
    "section_ids",
    "select",
    "shared_text",
    "split_spec",
]
