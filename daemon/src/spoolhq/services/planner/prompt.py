"""The planner's prompts, rendered with the context service's sandboxed templates.

The spec, the template description, the request and the tickets are untrusted: each is
only ever a variable, escaped for its own tag block, never template source. A project
can override a template with ``<workspace>/prompts/planner.md.j2`` (planning),
``ui-spec.md.j2`` (the design run) or ``ticket-draft.md.j2`` (drafting tickets from a
request) there.
"""

from collections.abc import Sequence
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
from spoolhq.services.planner.validate import next_id
from spoolhq.services.tickets import Ticket
from spoolhq.services.uispec import parse_ui_spec, shared_text

PLANNER_TEMPLATE = "planner.md.j2"
DRAFT_TEMPLATE = "ticket-draft.md.j2"
UI_SPEC_TEMPLATE = "ui-spec.md.j2"
MAX_UI_SPEC_CHARS = 40_000
"""A longer UI spec reaches the planner without the text of its screens."""
MAX_UI_FILES_CHARS = 8_000
UI_SPEC_CUT = (
    f"[trimmed: the UI spec is over {MAX_UI_SPEC_CHARS:,} characters, so each screen has only "
    "its heading and fields here]"
)


def _kept(tickets: Sequence[Ticket]) -> list[dict[str, Any]]:
    def esc(text: str) -> str:
        return escape_closing_tag(text, "kept_tickets")

    return [
        {
            "id": ticket.id,
            "title": esc(ticket.meta.title),
            "status": ticket.meta.status,
            "depends_on": ", ".join(ticket.meta.depends_on),
            "estimate_h": f"{ticket.meta.estimate_h:g}",
            "body": esc(ticket.text),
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


def ui_spec_block(ui_spec: str, tag: str = "ui_spec") -> dict[str, str | None]:
    """A UI spec (untrusted, already checked) for its ``<tag>`` block. Over the limit, the shared
    sections stay whole and each screen keeps its heading and fields, with a note."""
    note = None
    spec = parse_ui_spec(ui_spec).spec if len(ui_spec) > MAX_UI_SPEC_CHARS else None
    if spec is not None:
        screens = ["\n".join(takewhile(str.strip, s.text.split("\n"))) for s in spec.screens]
        ui_spec, note = "\n\n".join([shared_text(spec).rstrip(), *screens]), UI_SPEC_CUT
    return {"text": escape_closing_tag(ui_spec, tag), "note": note}


def _ui_files(paths: Sequence[str]) -> dict[str, Any] | None:
    """The paths (untrusted), one per line, that fit in ``MAX_UI_FILES_CHARS``."""
    lines = [escape_closing_tag(one_line(path), "ui_files") for path in paths]
    size, kept = 0, 0
    for line in lines:
        size += len(line) + 1
        if size > MAX_UI_FILES_CHARS:
            break
        kept += 1
    left = len(lines) - kept
    note = f"[trimmed: {left:,} of {len(lines):,} files left out]" if left else None
    return {"text": "\n".join(lines[:kept]), "note": note} if lines else None


def render_ui_spec_prompt(
    task: str,
    *,
    template_description: str | None = None,
    code_map: str | None = None,
    code_map_chars: int = 0,
    has_images: bool = False,
    previous_errors: Sequence[str] = (),
    override_dir: Path | None = None,
    shell_reads: bool = False,
    ui_files: Sequence[str] = (),
    previous_spec: str | None = None,
) -> str:
    """The design run's prompt; the runner adds the images' names at its end.
    ``ui_files`` are the tracked files that look like UI code, ``previous_spec`` the last
    spec, both untrusted."""
    variables: dict[str, Any] = {
        "task": escape_closing_tag(task, "task"),
        "template": (
            escape_closing_tag(template_description, "template") if template_description else None
        ),
        "code_map": _code_map(code_map, code_map_chars),
        "ui_files": _ui_files(ui_files),
        "previous_spec": ui_spec_block(previous_spec, "previous_spec") if previous_spec else None,
        "has_images": has_images,
        "previous_errors": list(previous_errors) or None,
        "shell_reads": shell_reads,
    }
    text, _ = render_template(UI_SPEC_TEMPLATE, variables, override_dir=override_dir)
    return text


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
    shell_reads: bool = False,
    home: NotesHome = ROOT,
    ui_spec: str | None = None,
) -> str:
    """The planner's prompt; ``override_dir`` is the workspace's ``prompts/`` folder.
    ``gates`` are the project's declared gates (``checks.declared_gates``).
    ``code_map`` (untrusted) is cut to ``code_map_chars``, least connected parts first;
    ``evidence`` (``collect_evidence``'s parts) to ``evidence_chars``, last parts first.
    ``shell_reads``: the backend reads only through shell commands (Codex).
    ``home``: where SpoolHQ writes its notes, which no item may rest on.
    ``ui_spec`` (untrusted): the plan's UI spec, or None without a UI."""
    variables: dict[str, Any] = {
        "spec": escape_closing_tag(spec, "spec"),
        "template": (
            escape_closing_tag(template_description, "template") if template_description else None
        ),
        "kept": _kept(existing.kept),
        "reusable": [ticket.id for ticket in existing.replaceable],
        "next_id": next_id(existing),
        "test_item": f"`{test_command}` passes",
        "previous_errors": list(previous_errors) if previous_errors else None,
        "code_map": _code_map(code_map, code_map_chars),
        "evidence": _evidence(evidence, evidence_chars),
        "gates": list(gates),
        "notes": home,
        "ui_spec": ui_spec_block(ui_spec) if ui_spec else None,
        "shell_reads": shell_reads,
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
) -> str:
    """The prompt that drafts tickets from ``request``: the spec (None when there is no
    real one) gets at most half of ``max_chars``, the code map a quarter; the existing
    tickets are listed by id, title, status and phase."""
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
            }
            for ticket in tickets
        ],
        "phase": max((ticket.meta.phase for ticket in tickets), default=0),
        "test_item": f"`{test_command}` passes",
        "previous_error": previous_error,
        "code_map": _code_map(code_map, min(code_map_chars, max_chars // 4)),
        "shell_reads": shell_reads,
    }
    text, _ = render_template(DRAFT_TEMPLATE, variables, override_dir=override_dir)
    return text
