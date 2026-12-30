"""Rendering prompts from Jinja2 templates in a sandbox.

Untrusted text (the ticket, the spec, the repository's notes, gate output, review notes,
user notes) is only ever passed to a template as a variable, never as template source:
templates are loaded by name from the package or from the workspace's ``prompts/``
folder. Each untrusted value sits in its own tag block (``<ticket>…</ticket>``), and any
copy of that block's closing tag inside the value is escaped here, before rendering,
so an override cannot forget it.
"""

import dataclasses
import re
from collections.abc import Callable, Iterable, Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from jinja2 import (
    BaseLoader,
    Environment,
    StrictUndefined,
    Template,
    TemplateNotFound,
    TemplateSyntaxError,
    UndefinedError,
)
from jinja2.exceptions import SecurityError
from jinja2.sandbox import SandboxedEnvironment

from spoolhq.core.agent_policy import READ_ONLY_GIT
from spoolhq.core.prompt_text import escape_closing_tag
from spoolhq.services.context.budget import (
    CLAUDE_MD_CAP,
    COMMAND_OUTPUT_MAX,
    DECISIONS_CAP,
    GATE_EXCERPT_MAX,
    MIN_CONTEXT_ROOM,
    PROGRESS_CAP,
    Trimmed,
    cap_excerpt,
    cap_spec,
    keep_connected,
    keep_head,
    keep_newest_entries,
    newest_entries,
    newest_lines,
    select_spec,
    words,
)
from spoolhq.services.context.errors import ContextBudgetError, PromptTemplateError
from spoolhq.services.context.model import (
    ContextInputs,
    FailingChanges,
    PreviousAttempt,
    ProductNote,
    RenderedPrompt,
)
from spoolhq.services.context.ui import ui_block
from spoolhq.services.notes import ROOT

PACKAGE = "spoolhq.services.context"
TEMPLATE_DIR = "prompts"
IMPLEMENTER_TEMPLATE = "implementer.md.j2"
DEFAULT_LABEL = "default"

LEFT_TAG = "left_by_reviews"
ASKED_TAG = "asked_before"
_AS_THEY_ARE = ("markers", "smoke_by_spoolhq", "offline", "plan_hidden")
_TEMPLATE_NAME_RE = re.compile(r"[a-z][a-z0-9_-]*\.md\.j2")
_FIT_ATTEMPTS = 3
CHANGED_TESTS_MAX = 20
"""The most tests listed as fixed, as new and as still failing."""
_UNDEFINED_NAME_RE = re.compile(r"'(?P<name>[^']+)' is undefined")


# Values ----------------------------------------------------------------------------


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _clean(text: str, tag: str) -> str:
    return escape_closing_tag(normalize_newlines(text), tag)


def fenced(text: str) -> str:
    """``text`` in a code fence longer than any backtick run inside it.

    Leading and trailing blank lines are left out; the text itself is unchanged.
    """
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    body = text.strip("\n")
    return f"{fence}\n{body}\n{fence}"


def code(text: str) -> str:
    """``text`` as an inline code span that its own backticks cannot end."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    ticks = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


# Templates -------------------------------------------------------------------------


class _PromptLoader(BaseLoader):
    """Loads ``<override_dir>/<name>`` if it exists, else the packaged default."""

    def __init__(self, override_dir: Path | None) -> None:
        self.override_dir = override_dir
        self.label = DEFAULT_LABEL

    def get_source(
        self, environment: Environment, template: str
    ) -> tuple[str, str, Callable[[], bool]]:
        if not _TEMPLATE_NAME_RE.fullmatch(template):
            raise TemplateNotFound(template)
        if self.override_dir is not None:
            path = self.override_dir / template
            if path.is_file():
                self.label = f"{self.override_dir.name}/{template}"
                source = normalize_newlines(path.read_text(encoding="utf-8"))
                return source, self.label, lambda: False
        packaged = resources.files(PACKAGE).joinpath(TEMPLATE_DIR, template)
        if not packaged.is_file():
            raise TemplateNotFound(template)
        source = normalize_newlines(packaged.read_text(encoding="utf-8"))
        return source, f"{template} (default)", lambda: True


class PromptTemplate:
    """A loaded template; ``render`` turns every template failure into a one-liner."""

    def __init__(self, name: str, *, override_dir: Path | None = None) -> None:
        loader = _PromptLoader(override_dir)
        env = SandboxedEnvironment(
            loader=loader,
            undefined=StrictUndefined,
            autoescape=False,
            keep_trailing_newline=True,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        env.filters["fenced"] = fenced
        env.filters["code"] = code
        try:
            self._template: Template = env.get_template(name)
        except TemplateSyntaxError as exc:
            where = exc.filename or name
            raise PromptTemplateError(
                f"{where}: syntax error at line {exc.lineno}: {exc.message}"
            ) from exc
        except TemplateNotFound as exc:
            raise PromptTemplateError(f"no prompt template named {name!r}") from exc
        self.label = loader.label
        self.filename = self._template.filename or name

    def render(self, variables: Mapping[str, Any]) -> str:
        """Render with ``\\n`` line endings only, ending with exactly one newline."""
        where = self.filename
        try:
            text = self._template.render(variables)
        except SecurityError as exc:
            raise PromptTemplateError(f"{where}: not allowed in a SpoolHQ template: {exc}") from exc
        except UndefinedError as exc:
            match = _UNDEFINED_NAME_RE.fullmatch(str(exc))
            what = f"undefined variable '{match['name']}'" if match else f"undefined value: {exc}"
            line = _template_line(exc, where)
            suffix = f" (line {line})" if line is not None else ""
            raise PromptTemplateError(f"{where}: {what}{suffix}") from exc
        except Exception as exc:  # anything else an override can trigger, e.g. 1 + 'a'
            raise PromptTemplateError(f"{where}: error while rendering: {exc}") from exc
        return normalize_newlines(text).rstrip("\n") + "\n"


def _template_line(exc: BaseException, filename: str) -> int | None:
    """The template line of the innermost frame Jinja attributed to ``filename``."""
    line = None
    tb = exc.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == filename:
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


def spec_block(spec: str | None, ticket: str) -> dict[str, str | None] | None:
    """The ``spec`` variable of the reviewer's and the resolver's prompts: its text for
    ``ticket``, capped and escaped, and a note when it was cut. None without a spec."""
    if spec is None:
        return None
    kept = cap_spec(spec, ticket)
    return {"text": escape_closing_tag(kept.text, "spec"), "note": kept.note}


def render_template(
    name: str, variables: Mapping[str, Any], *, override_dir: Path | None = None
) -> tuple[str, str]:
    """Render the template ``name`` (an override in ``override_dir`` wins).

    Returns the text and ``"default"`` or the override's path relative to the workspace.
    Callers must escape untrusted values first (see ``escape_closing_tag``).
    """
    template = PromptTemplate(name, override_dir=override_dir)
    return template.render(variables), template.label


def template_text(name: str, *, override_dir: Path | None = None) -> str:
    """The source of the template ``render_template`` would use."""
    env = Environment()  # noqa: S701 - only read, never rendered
    return _PromptLoader(override_dir).get_source(env, name)[0]


# The implementer prompt ------------------------------------------------------------


def _ticket_vars(inputs: ContextInputs) -> dict[str, Any]:
    ticket = inputs.ticket
    return {
        "id": _clean(ticket.id, "ticket"),
        "title": _clean(ticket.title, "ticket"),
        "body": _clean(ticket.body, "ticket"),
        "inputs": [_clean(path, "ticket") for path in ticket.inputs],
        "note": _clean(ticket.note or "", "ticket"),
        "review_required": ticket.review_required,
        "depends_on": [
            {
                "id": _clean(dep.id, "ticket"),
                "title": _clean(dep.title, "ticket"),
                "status": _clean(dep.status, "ticket"),
            }
            for dep in ticket.depends_on
        ],
    }


def product_vars(notes: Iterable[ProductNote], tag: str) -> list[dict[str, str]]:
    """Product problems as template values, each escaped for the block ``tag``."""
    return [
        {key: _clean(value, tag) for key, value in dataclasses.asdict(note).items()}
        for note in notes
    ]


def _change_vars(changes: FailingChanges | None, tag: str) -> dict[str, Any] | None:
    if changes is None:
        return None
    groups = (("Fixed", changes.fixed), ("New", changes.new), ("Still failing", changes.still))
    most = CHANGED_TESTS_MAX
    shown = [(label, [_clean(n, tag) for n in t[:most]], len(t) - most) for label, t in groups]
    return {"since": changes.since, "groups": shown}


def _previous_vars(previous: PreviousAttempt | None) -> dict[str, Any] | None:
    if previous is None:
        return None
    tag = "previous_attempt"
    return {
        "kind": previous.kind,
        "number": previous.number,
        "failing_tests": [_clean(name, tag) for name in previous.failing_tests],
        "failing_changes": _change_vars(previous.failing_changes, tag),
        "gate_failures": [
            {
                "command": _clean(failure.command, tag),
                "exit_code": failure.exit_code,
                "timed_out": failure.timed_out,
                "output": _clean(cap_excerpt(normalize_newlines(failure.output_excerpt)), tag),
            }
            for failure in previous.gate_failures
        ],
        "review_notes": [
            {
                "item": _clean(note.item, tag),
                "met": note.met,
                "reason": _clean(note.reason, tag),
                "label": note.label or ("met" if note.met else "not met"),
            }
            for note in previous.review_notes
        ],
        "product_problems": product_vars(previous.product_problems, tag),
        "conflict_files": [_clean(path, tag) for path in previous.conflict_files],
        "user_note": _clean(previous.user_note, tag) if previous.user_note else None,
        "pr_review": (
            _clean(cap_excerpt(normalize_newlines(previous.pr_review)), tag)
            if previous.pr_review
            else None
        ),
        "system_note": _clean(previous.system_note, tag) if previous.system_note else None,
        "attempt": previous.attempt,
        "budget": previous.budget,
        "failure_class": _clean(previous.failure_class, tag) if previous.failure_class else None,
        "format_command": _clean(previous.format_command or "", tag) or None,
        "lint_command": _clean(previous.lint_command or "", tag) or None,
        "denied": [_clean(command, tag) for command in previous.denied],
        "failed_commands": [
            {
                "command": _clean(failed.command, tag),
                "exit_code": failed.exit_code,
                "output": _clean(failed.output, tag),
            }
            for failed in previous.failed_commands
        ],
        "interrupted_commands": [
            {
                "command": _clean(stopped.command, tag),
                "exit_code": stopped.exit_code,
                "seconds": None if stopped.duration_s is None else f"{stopped.duration_s:.0f}",
            }
            for stopped in previous.interrupted_commands
        ],
        "excerpt_max": f"{GATE_EXCERPT_MAX:,}",
        "command_output_max": f"{COMMAND_OUTPUT_MAX:,}",
    }


_Trimmer = Callable[[str, int, set[str]], Trimmed]


def _decisions_trimmer(text: str, room: int, _: set[str]) -> Trimmed:
    return keep_newest_entries(text, room, cap=DECISIONS_CAP)


def _slots(inputs: ContextInputs) -> tuple[tuple[str, str, _Trimmer], ...]:
    """(variable and tag name, label in cut notes, trimmer) in the order they are filled;
    the code map comes last, within ``code_map_chars``."""
    home, cap = inputs.repo_docs.home, inputs.code_map_chars
    own: list[tuple[str, str, _Trimmer]] = []
    if home.own:
        own = [("repo_decisions", ROOT.decisions, _decisions_trimmer)]
    return (
        ("claude_md", "CLAUDE.md", lambda text, room, _: keep_head(text, room, cap=CLAUDE_MD_CAP)),
        ("spec", "CONTEXT.md", lambda text, room, ws: select_spec(text, room, ticket_words=ws)),
        (
            "progress_log",
            home.progress,
            lambda text, room, _: keep_newest_entries(text, room, cap=PROGRESS_CAP),
        ),
        ("decisions", home.decisions, _decisions_trimmer),
        *own,
        ("code_map", "code map", lambda text, room, _: keep_connected(text, room, cap=cap)),
    )


def _slot_sources(inputs: ContextInputs) -> dict[str, str | None]:
    docs = inputs.repo_docs
    progress, decisions, repo = docs.progress_md, docs.decisions_md, docs.repo_decisions_md
    return {
        "claude_md": docs.claude_md,
        "spec": inputs.spec,
        "progress_log": newest_entries(progress, inputs.progress_entries) if progress else progress,
        "decisions": (
            newest_lines(decisions, inputs.decisions_lines)
            if decisions and not docs.decisions_selected
            else decisions
        ),
        "repo_decisions": newest_lines(repo, inputs.decisions_lines) if repo else repo,
        "code_map": inputs.code_map if inputs.code_map_chars else None,
    }


def build_implementer_prompt(
    inputs: ContextInputs, *, override_dir: Path | None = None
) -> RenderedPrompt:
    """The implementer agent's prompt for ``inputs``, within ``inputs.max_chars``.

    ``override_dir`` is the workspace's ``prompts/`` folder; its ``implementer.md.j2``
    replaces the default template if it exists. Raises ContextBudgetError if the
    untrimmable parts alone leave less than 2,000 characters for the rest, and
    PromptTemplateError for a broken override.
    """
    template = PromptTemplate(IMPLEMENTER_TEMPLATE, override_dir=override_dir)
    slots = _slots(inputs)
    variables: dict[str, Any] = {
        "ticket": _ticket_vars(inputs),
        "ui_spec": ui_block(inputs.ui, ()),
        "previous": _previous_vars(inputs.previous),
        "left_problems": product_vars(inputs.left_problems, LEFT_TAG),
        "asked_before": product_vars(inputs.asked_before, ASKED_TAG),
        "commands": [
            (normalize_newlines(name), normalize_newlines(command))
            for name, command in inputs.commands.items()
        ],
        "read_only_git": list(READ_ONLY_GIT),
        **{name: getattr(inputs, name) for name in _AS_THEY_ARE},
        "setup": (
            {
                "dependencies": inputs.setup.dependencies,
                "installed": inputs.setup.not_installed is None,
                "output": _clean(inputs.setup.not_installed or "", "install_output"),
            }
            if inputs.setup
            else None
        ),
        "not_installed": _clean(inputs.not_installed or "", "install_output"),
        "decision_areas": list(inputs.decision_areas),
        "acceptance": (
            {
                "file": inputs.acceptance[0],
                "folder": inputs.acceptance[1],
                "withdrawn": _clean(
                    "\n".join(f"- {name}: {why}" for name, why in inputs.withdrawn_cases),
                    "withdrawn_cases",
                ),
            }
            if inputs.acceptance
            else None
        ),
        "notes": inputs.repo_docs.home,
        "repo_progress": inputs.repo_docs.repo_progress,
        "repo_decisions": None,
        **{name: None for name, _, _ in slots},
    }
    cuts: list[str] = []
    current = len(template.render(variables))
    if (
        inputs.max_chars - current < MIN_CONTEXT_ROOM
        and inputs.previous
        and inputs.previous.gate_failures
    ):
        # Fail soft: a gate failure must never stop the retry, so each gate is cut to its
        # summary line.
        minimal = [
            dataclasses.replace(failure, output_excerpt=failure.summary or "[output left out]")
            for failure in inputs.previous.gate_failures
        ]
        previous = dataclasses.replace(inputs.previous, gate_failures=tuple(minimal))
        variables["previous"] = _previous_vars(previous)
        current = len(template.render(variables))
        cuts.append("gate output: [trimmed: summaries only, no room]")
    for name, what in (("left_problems", "left by"), ("asked_before", "asked by")):
        while inputs.max_chars - current < MIN_CONTEXT_ROOM and variables[name]:
            # Never a reason to stop the ticket either: the oldest go first.
            variables[name].pop()
            current = len(template.render(variables))
            cuts.append(f"a problem {what} an earlier review: [trimmed: left out, no room]")
    if inputs.max_chars - current < MIN_CONTEXT_ROOM:
        raise ContextBudgetError(
            f"ticket {inputs.ticket.id} needs {current:,} characters before any context; "
            "raise context.max_chars in project.yaml"
        )

    if inputs.ui is not None:  # before any other context, each screen whole or not at all
        shown: list[str] = []
        for file, _ in inputs.ui.screens:
            candidate = {**variables, "ui_spec": ui_block(inputs.ui, [*shown, file])}
            if (size := len(template.render(candidate))) <= inputs.max_chars:
                shown.append(file)
                variables, current = candidate, size
        if note := variables["ui_spec"]["note"]:
            cuts.append(f"UI spec: {note}")

    ticket_words = words(f"{inputs.ticket.title}\n{inputs.ticket.body}")
    sources = _slot_sources(inputs)
    for name, label, trim in slots:
        raw = sources[name]
        prefix = f"{label}: "
        notes = [n.removeprefix(prefix) for n in inputs.repo_docs.notes if n.startswith(prefix)]
        cuts += [f"{label}: {note}" for note in notes]
        if raw is None:
            if notes:  # a skipped file: its block holds only the note
                candidate = {**variables, name: {"text": "", "note": "\n".join(notes)}}
                if (size := len(template.render(candidate))) <= inputs.max_chars:
                    variables, current = candidate, size
            continue
        text = _clean(raw, name)
        if not text.strip():
            continue
        # The block's own lines (tags, fence, heading), measured with the whole text.
        with_all = len(template.render({**variables, name: {"text": text, "note": None}}))
        room = inputs.max_chars - current - (with_all - current - len(text))
        # The estimate can be a few characters off once a cut changes the blank lines
        # around the text; shrink the room by the overshoot and try again.
        for _ in range(_FIT_ATTEMPTS):
            trimmed = trim(text, room, ticket_words)
            note = "\n".join(n for n in (trimmed.note, *notes) if n) or None
            candidate = {**variables, name: {"text": trimmed.text, "note": note}}
            size = len(template.render(candidate))
            if not trimmed.text.strip() or size <= inputs.max_chars:
                break
            room -= size - inputs.max_chars
        if not trimmed.text.strip() or size > inputs.max_chars:
            cuts.append(f"{label}: [trimmed: left out, no room]")
            continue
        if trimmed.note is not None:
            cuts.append(f"{label}: {trimmed.note}")
        variables = candidate
        current = size

    text = template.render(variables)
    if len(text) > inputs.max_chars:
        raise ContextBudgetError(
            f"{template.filename}: the prompt has {len(text):,} characters, more than "
            f"context.max_chars ({inputs.max_chars:,}); check the template"
        )
    return RenderedPrompt(text=text, chars=len(text), cuts=tuple(cuts), template=template.label)
