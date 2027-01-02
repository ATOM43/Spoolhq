"""The planner's prompts, rendered with the context service's sandboxed templates.

The spec, the template description, the request and the tickets are untrusted: each is
only ever a variable, escaped for its own tag block, never template source. A project
can override a template with ``<workspace>/prompts/planner.md.j2`` (planning),
``ui-spec.md.j2`` (the design run), ``ticket-draft.md.j2`` (drafting tickets from a
request), ``describe.md.j2`` (describing an existing project) or ``audit.md.j2`` (what an
agent reads in an audit) there.
"""

import json
import re
from collections.abc import Mapping, Sequence
from itertools import takewhile
from pathlib import Path
from typing import Any

from spoolhq.services.context import (
    escape_closing_tag,
    keep_connected,
    keep_head,
    render_template,
)
from spoolhq.services.notes import ROOT, NotesHome
from spoolhq.services.planner.evidence import Source, trim_evidence
from spoolhq.services.planner.model import one_line
from spoolhq.services.planner.store import Existing
from spoolhq.services.planner.task_parts import SHOWN, Part, shorten
from spoolhq.services.planner.ui_present import UiWork
from spoolhq.services.planner.validate import next_id
from spoolhq.services.projects import DEFAULT_TICKET_LINES
from spoolhq.services.scheduler import UiScreens
from spoolhq.services.tickets import Ticket
from spoolhq.services.uispec import Screen, UiSpec, parse_ui_spec, screen_file, shared_text

PLANNER_TEMPLATE = "planner.md.j2"
DRAFT_TEMPLATE = "ticket-draft.md.j2"
DESCRIBE_TEMPLATE = "describe.md.j2"
AUDIT_TEMPLATE = "audit.md.j2"
MAX_AUDIT_LIST_CHARS = 12_000
"""For the files that the audit's agent reads, and for the folders."""
MAX_UI_SPEC_CHARS = 40_000
"""A longer UI spec reaches the planner without the text of its screens."""
MAX_SCREENS_CHARS = 8_000
"""For the approved screens that a bug's ticket may name."""
MAX_ABOUT = 120
MAX_NAMES_CHARS = 4_000
"""For the folders and for the documentation files that a description starts from."""
UI_SPEC_CUT = (
    f"[trimmed: the UI spec is over {MAX_UI_SPEC_CHARS:,} characters, so each screen has only "
    "its heading and fields here]"
)

_STATUS_RE = re.compile(r"(?im)^([ \t]*status[ \t]*:).*$")


def _kept(tickets: Sequence[Ticket]) -> list[dict[str, Any]]:
    """Open tickets in full. A finished one is one line: its work is in the code."""

    def esc(text: str) -> str:
        return escape_closing_tag(text, "kept_tickets")

    return [
        {
            "id": ticket.id,
            "title": esc(one_line(ticket.meta.title)),
            "feature": ticket.meta.feature,
            "status": ticket.meta.status,
            "depends_on": ", ".join(ticket.meta.depends_on),
            "estimate_h": f"{ticket.meta.estimate_h:g}",
            "body": esc(ticket.text) if ticket.meta.status != "done" else "",
            "screens": esc(", ".join(map(one_line, ticket.meta.screens))),
            "ui_shell": ticket.meta.ui_shell,
        }
        for ticket in tickets
    ]


def _code_map(code_map: str | None, chars: int) -> dict[str, Any] | None:
    """``code_map`` (untrusted) cut to ``chars``, least connected parts first."""
    if not code_map or not chars:
        return None
    trimmed = keep_connected(escape_closing_tag(code_map, "code_map"), chars, cap=chars)
    return {"text": trimmed.text, "note": trimmed.note} if trimmed.text.strip() else None


def _evidence(parts: Sequence[Source], chars: int) -> dict[str, Any] | None:
    """The inventory's parts (untrusted) that fit in ``chars``, least useful cut first."""
    if not parts or chars <= 0:
        return None
    text, note = trim_evidence(list(parts), chars)
    if not text:
        return None
    note = escape_closing_tag(note, "evidence") if note else None
    return {"text": escape_closing_tag(text, "evidence"), "note": note}


def _heads(screens: Sequence[Screen]) -> list[str]:
    return ["\n".join(takewhile(str.strip, screen.text.split("\n"))) for screen in screens]


def _feature_spec(spec: UiSpec, work: UiWork) -> tuple[str, str | None]:
    """The shared sections, the feature's own screens, and a line for every other one. A shell
    that the feature doesn't change says that it exists, whatever the spec says."""
    shared = shared_text(spec)
    if not work.shell:  # its status is its first field of that name
        for section in spec.shared:
            if section.name == "Shell":
                there = _STATUS_RE.sub(r"\1 existing", section.text, count=1)
                shared = shared.replace(section.text, there, 1)
    own = [screen for screen in spec.screens if screen.id in (work.screens or ())]
    lines = [
        f"- {screen.id}: {screen.route or 'none'}, is there already"
        for screen in spec.screens
        if screen not in own
    ]
    rest = ["\n".join(["Every other screen, which no ticket builds:", *lines])] if lines else []

    def text(screens: Sequence[str]) -> str:
        return "\n\n".join(part.rstrip() for part in (shared, *screens, *rest)) + "\n"

    whole = text([screen.text for screen in own])
    if len(whole) <= MAX_UI_SPEC_CHARS:
        return whole, None
    return text(_heads(own)), UI_SPEC_CUT


def ui_spec_block(ui_spec: str, work: UiWork | None = None) -> dict[str, str | None]:
    """A UI spec (untrusted, already checked) for its tag block. Over the limit, the shared sections
    stay whole and each screen keeps its heading and fields, with a note. Of a feature's spec
    only what is its ``work`` is there in full."""
    note = None
    if work is not None and work.screens is not None:
        spec = parse_ui_spec(ui_spec, reachable=()).spec
        if spec is not None:
            ui_spec, note = _feature_spec(spec, work)
    elif len(ui_spec) > MAX_UI_SPEC_CHARS and (spec := parse_ui_spec(ui_spec).spec):
        ui_spec = "\n\n".join([shared_text(spec).rstrip(), *_heads(spec.screens)])
        note = UI_SPEC_CUT
    return {"text": escape_closing_tag(ui_spec, "ui_spec"), "note": note}


def _whole_lines(
    items: Sequence[str], tag: str, chars: int, what: str = "files"
) -> dict[str, Any] | None:
    """The items (untrusted), one per line, that fit in ``chars``."""
    lines = [escape_closing_tag(one_line(item), tag) for item in items]
    size, kept = 0, 0
    for line in lines:
        size += len(line) + 1
        if size > chars:
            break
        kept += 1
    left = len(lines) - kept
    note = f"[trimmed: {left:,} of {len(lines):,} {what} left out]" if left else None
    return {"text": "\n".join(lines[:kept]), "note": note} if lines else None


def _json_lines(items: Sequence[Mapping[str, Any]], tag: str) -> str:
    """The items (untrusted), one JSON object per line."""
    lines = [json.dumps(item, ensure_ascii=False) for item in items]
    return escape_closing_tag("\n".join(lines), tag)


def _screen_line(screen: Screen) -> str:
    """Its id, its route and the first line that describes it."""
    lines = screen.text.split("\n\n", 1)[1:]
    about = [line for line in "\n".join(lines).split("\n") if line.strip() and line[0] != "#"]
    shown = [shorten(about[0], MAX_ABOUT)] if about else []
    return " · ".join([screen.id, screen.route or "none", *shown])


def render_planner_prompt(
    spec: str,
    existing: Existing,
    test_command: str,
    *,
    template_description: str | None = None,
    previous_errors: Sequence[str] | None = None,
    override_dir: Path | None = None,
    code_map: str | None = None,
    code_map_chars: int = 0,
    evidence: Sequence[Source] = (),
    evidence_chars: int = 0,
    gates: Sequence[str] = (),
    commands: Sequence[str] = (),
    shell_reads: bool = False,
    home: NotesHome = ROOT,
    ui_spec: str | None = None,
    ui_work: UiWork | None = None,
    template_pending: bool = False,
    new_stack: str | None = None,
    setup_ticket: str | None = None,
    existing_code: bool = False,
    added_scope: Sequence[str] = (),
    parts: Sequence[Part] = (),
    product: str | None = None,
    bug: bool = False,
    screens: Sequence[Screen] = (),
    has_images: bool = False,
    image_notes: Sequence[Mapping[str, str]] = (),
    max_ticket_lines: int = DEFAULT_TICKET_LINES,
) -> str:
    """The planner's prompt; ``override_dir`` is the workspace's ``prompts/`` folder.
    ``gates`` are the project's declared gates (``checks.declared_gates``),
    ``commands`` its declared commands.
    ``code_map`` (untrusted) is cut to ``code_map_chars``, least connected parts first;
    ``evidence`` (``collect_evidence``'s parts) to ``evidence_chars``, last parts first.
    ``shell_reads``: the backend reads only through shell commands (Codex).
    ``home``: where SpoolHQ writes its notes, which no item may rest on.
    ``ui_spec`` (untrusted): the plan's UI spec, or None without a UI. ``ui_work``: which
    part of it is the feature's.
    ``template_pending``: the template is chosen, and applied when the plan is approved.
    ``new_stack`` (untrusted): the stack the plan's first ticket sets up, when no template
    fits; ``setup_ticket`` a kept ticket that does it already. ``existing_code``: the code is
    there, and that ticket only adds what lint and the tests need; ``added_scope`` (untrusted)
    are the lines SpoolHQ adds to its scope.
    ``parts`` (untrusted): the spec's parts, which the plan's ``coverage`` answers.
    ``product`` (untrusted): ``CONTEXT.md`` as background, when ``spec`` is a brief.
    ``bug``: the brief is a report. ``screens`` (untrusted) are the approved ones, which its
    tickets may name; ``has_images``: its run gets the report's screenshots, of which the user
    says what is in ``image_notes``. ``max_ticket_lines``: ``context.max_ticket_lines``."""
    variables: dict[str, Any] = {
        "spec": escape_closing_tag(spec, "spec"),
        "product": escape_closing_tag(product, "product") if product else None,
        "bug": bug,
        "screens": _whole_lines(
            list(map(_screen_line, screens)), "screens", MAX_SCREENS_CHARS, "screens"
        ),
        "has_images": has_images,
        "image_notes": _json_lines(image_notes, "image_notes"),
        "max_ticket_lines": max_ticket_lines,
        "template": (
            escape_closing_tag(template_description, "template") if template_description else None
        ),
        "template_pending": template_pending,
        "new_stack": escape_closing_tag(new_stack, "new_stack") if new_stack else None,
        "setup_ticket": setup_ticket,
        "existing_code": existing_code,
        "added_scope": [escape_closing_tag(line, "added_scope") for line in added_scope],
        "kept": _kept(existing.kept),
        "reusable": [ticket.id for ticket in existing.replaceable],
        "next_id": next_id(existing),
        "test_item": f"`{test_command}` passes",
        "previous_errors": list(previous_errors) if previous_errors else None,
        "code_map": _code_map(code_map, code_map_chars),
        "evidence": _evidence(evidence, evidence_chars),
        "gates": list(gates),
        "commands": list(commands),
        "notes": home,
        "ui_spec": ui_spec_block(ui_spec, ui_work) if ui_spec else None,
        "shell_reads": shell_reads,
        "parts": [
            {"id": part.id, "text": escape_closing_tag(one_line(part.text)[:SHOWN], "parts")}
            for part in parts
        ],
    }
    text, _ = render_template(PLANNER_TEMPLATE, variables, override_dir=override_dir)
    return text


def render_draft_prompt(
    request: str,
    spec: str | None,
    tickets: Sequence[Ticket],
    test_command: str,
    *,
    max_chars: int,
    previous_error: str | None = None,
    override_dir: Path | None = None,
    code_map: str | None = None,
    code_map_chars: int = 0,
    shell_reads: bool = False,
    ui: UiScreens | None = None,
    commands: Sequence[str] = (),
) -> str:
    """The prompt that drafts tickets from ``request``: the spec (None when there is no
    real one) gets at most half of ``max_chars``, the code map a quarter, the screens of the
    UI spec (``ui``, untrusted, None without one) an eighth; the existing tickets are listed
    by id, title, status and phase, and with a UI spec by their screens."""
    listed = (
        [
            f"- {screen.id} · {screen.route or 'none'} · {screen.status}"
            + (f" · {screen_file(screen.id)}" if ui.committed else "")
            for screen in ui.screens
        ]
        if ui
        else []
    )
    trimmed = keep_head(escape_closing_tag(spec, "spec"), max_chars // 2) if spec else None
    variables: dict[str, Any] = {
        "request": escape_closing_tag(request, "request"),
        "spec": (
            {"text": trimmed.text, "note": trimmed.note}
            if trimmed is not None and trimmed.text.strip()
            else None
        ),
        "tickets": [
            {
                "id": ticket.id,
                "title": escape_closing_tag(ticket.meta.title, "tickets"),
                "status": ticket.meta.status,
                "phase": ticket.meta.phase,
                "screens": escape_closing_tag(
                    ", ".join(map(one_line, ticket.meta.screens)), "tickets"
                ),
            }
            for ticket in tickets
        ],
        "phase": max((ticket.meta.phase for ticket in tickets), default=0),
        "test_item": f"`{test_command}` passes",
        "previous_error": previous_error,
        "commands": list(commands),
        "code_map": _code_map(code_map, min(code_map_chars, max_chars // 4)),
        "has_ui": ui is not None,
        "ui_screens": _whole_lines(listed, "ui_screens", max_chars // 8, "screens"),
        "shell_reads": shell_reads,
    }
    text, _ = render_template(DRAFT_TEMPLATE, variables, override_dir=override_dir)
    return text


def render_describe_prompt(
    folders: Sequence[str],
    docs: Sequence[str],
    *,
    previous_error: str | None = None,
    override_dir: Path | None = None,
    code_map: str | None = None,
    code_map_chars: int = 0,
    shell_reads: bool = False,
) -> str:
    """The prompt that describes an existing project from its code. ``folders`` are its top
    folders and ``docs`` its documentation files; both are untrusted, like the code map."""
    variables: dict[str, Any] = {
        "folders": _whole_lines(folders, "folders", MAX_NAMES_CHARS, "folders"),
        "docs": _whole_lines(docs, "documentation", MAX_NAMES_CHARS),
        "code_map": _code_map(code_map, code_map_chars),
        "previous_error": previous_error,
        "shell_reads": shell_reads,
    }
    text, _ = render_template(DESCRIBE_TEMPLATE, variables, override_dir=override_dir)
    return text


def render_audit_prompt(
    files: Sequence[str],
    folders: Sequence[str],
    measured: Sequence[Mapping[str, Any]],
    earlier: Sequence[Mapping[str, Any]],
    *,
    structure: Mapping[str, Any] | None = None,
    wish: str | None = None,
    previous_error: str | None = None,
    override_dir: Path | None = None,
    code_map: str | None = None,
    code_map_chars: int = 0,
    shell_reads: bool = False,
) -> str:
    """The prompt of the agent that reads in an audit. Everything from the repository and from
    an earlier answer is untrusted."""
    variables: dict[str, Any] = {
        "files": _whole_lines(files, "worst_files", MAX_AUDIT_LIST_CHARS),
        "folders": _whole_lines(folders, "folders", MAX_AUDIT_LIST_CHARS, "folders"),
        "measured": _json_lines(measured, "measured"),
        "earlier": _json_lines(earlier, "earlier_findings"),
        "structure": _json_lines([structure], "structure") if structure else "",
        "wish": escape_closing_tag(wish, "wish") if wish else "",
        "code_map": _code_map(code_map, code_map_chars),
        "previous_error": previous_error,
        "shell_reads": shell_reads,
    }
    text, _ = render_template(AUDIT_TEMPLATE, variables, override_dir=override_dir)
    return text
