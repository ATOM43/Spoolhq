"""``author_ui_spec()``: one read-only agent run that writes the plan's UI spec.

It runs before the planner, in the project's repository, with the task and the user's
reference images. Code checks the answer (the format, that every image was seen and is
used or explained, and what it says about the existing code: ``ui_claims.py`` and
``ui_routes.py``); a wrong one is asked again once with the errors, and a second one
fails: the planner never starts without the spec. A model that says it can't see an image
is not asked again. Nothing is written here; ``runloop/ui_spec.py`` keeps the draft.
"""

import json
import os
import re
import threading
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from spoolhq.core.tokens import weighted_tokens
from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    Budget,
    Message,
    Outcome,
    PolicyError,
    RunResult,
    ToolCall,
    ToolResult,
    reads_with_shell,
    repo_settings_refusal,
    with_images,
)
from spoolhq.services.agents.runner import RawCallback
from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.planner.prompt import render_ui_spec_prompt
from spoolhq.services.planner.ui_claims import (
    earlier_decisions,
    recorded_changes,
    repo_files,
    route_problems,
)
from spoolhq.services.planner.ui_routes import MAX_ROUTES, RouteNote, found_routes, read_routes
from spoolhq.services.projects import Project
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.uispec import (
    Status,
    UiSpec,
    check_references,
    check_sources,
    compare_specs,
    parse_ui_spec,
)

UI_SPEC_FILE = "UI.md"
UI_SPEC_MAX_TURNS = 60
ATTEMPTS = 2
IMAGE_ENDINGS = (".png", ".jpg", ".jpeg")
MAX_SHOWS = 200
MAX_REASON = 200
MAX_LISTED = 10
_FENCE_RE = re.compile(r"\A```[A-Za-z]*\n(.*)\n```\Z", re.DOTALL)


def _shows(value: str | None) -> str | None:
    if value is None:
        return None
    value = one_line(value)
    if not value:
        raise ValueError("must say what the image shows, or be null")
    if len(value) > MAX_SHOWS:
        raise ValueError(f"has {len(value)} characters, at most {MAX_SHOWS}")
    return value


def _unused(value: str | None) -> str | None:
    return one_line(value) or None if value is not None else None


class ImageNote(BaseModel):
    """What the agent said about one reference image."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    file: str
    shows: Annotated[str | None, AfterValidator(_shows)]
    """None when the agent couldn't see the image."""
    unused: Annotated[str | None, AfterValidator(_unused)] = Field(default=None)
    """Why no screen uses the image."""


_IMAGES = TypeAdapter(tuple[ImageNote, ...])


@dataclass(frozen=True)
class UiSpecResult:
    """What the design run did; ``text`` is the checked spec, None with an ``error``."""

    outcome: Outcome
    error: str | None
    text: str | None
    images: tuple[ImageNote, ...]
    changes: tuple[str, ...]
    """What changed since the last spec; empty without one."""
    routes: tuple[RouteNote, ...]
    """What the agent said about each route that code found."""
    attempts: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_micro_usd: int | None


# --- the reference images ---------------------------------------------------------------


@dataclass(frozen=True)
class References:
    """The files in ``context.ui_references_dir``, repo-relative and sorted."""

    images: tuple[str, ...]
    skipped: tuple[str, ...]
    """Files whose name doesn't end like an image's."""


def reference_files(settings: Project) -> References:
    """The folder's files, subfolders included; none when it is missing. A linked folder
    is listed as an image, so that ``with_images`` refuses it instead of nobody seeing it."""
    root = settings.repo_path / settings.context.ui_references_dir
    images: list[str] = []
    skipped: list[str] = []

    def fail(exc: OSError) -> None:
        raise exc

    for base, folders, files in os.walk(root, onerror=fail) if root.is_dir() else ():
        inside = Path(base).relative_to(settings.repo_path)
        for name in files:
            image = name.lower().endswith(IMAGE_ENDINGS)
            (images if image else skipped).append((inside / name).as_posix())
        links = [n for n in folders if os.path.islink(p := Path(base, n)) or os.path.isjunction(p)]
        images += [(inside / name).as_posix() for name in links]
    return References(tuple(sorted(images)), tuple(sorted(skipped)))


def design_policy(settings: Project, home: Path) -> tuple[AgentPolicy, References]:
    """The planner's read-only policy with the reference images; raises PlannerError for
    an image that may not reach an agent, or too many."""
    policy = AgentPolicy.read_only_for(settings.repo_path, home, role="planner")
    try:
        found = reference_files(settings)
        return with_images(policy, settings.context.ui_references_dir, found.images), found
    except PolicyError as exc:
        raise PlannerError(str(exc)) from exc
    except OSError as exc:
        raise PlannerError(f"cannot read {settings.context.ui_references_dir}: {exc}") from exc


def skipped_note(settings: Project, skipped: Sequence[str]) -> str | None:
    if not skipped:
        return None
    names = ", ".join(one_line(name) for name in skipped[:MAX_LISTED])
    more = f" and {len(skipped) - MAX_LISTED} more" if len(skipped) > MAX_LISTED else ""
    folder = settings.context.ui_references_dir
    return f"skipped in {folder}, not a PNG or JPEG: {names}{more}"


# --- what a spec says, in one line ------------------------------------------------------


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def assumption_count(spec: UiSpec) -> int:
    """The lines under ``## Assumptions``, or its list items when it is a list."""
    text = next((s.text for s in spec.shared if s.name == "Assumptions"), "")
    lines = [line.rstrip() for line in text.split("\n")[1:] if line.strip()]
    lines = [line for line in lines if line.startswith(("- ", "* "))] or lines
    if len(lines) == 1 and lines[0].strip("-*. ").casefold() == "none":
        return 0
    return len(lines)


def _to_check(spec: UiSpec, found: References, changes: int, routes: int) -> list[str]:
    """The non-zero counts of what the user should look at."""
    unused = [p for p in check_references(spec, found.images) if p.code == "unused-image"]
    without = sum(not s.references for s in spec.screens if s.status != "existing")
    counts = [
        (without, f"{without} without an image"),
        (n := assumption_count(spec), _plural(n, "assumption")),
        (len(unused), _plural(len(unused), "unused image")),
        (len(found.skipped), _plural(len(found.skipped), "skipped file")),
        (changes, f"{_plural(changes, 'change')} since the last spec"),
        (routes, f"{_plural(routes, 'route')} not found"),
    ]
    return [text for count, text in counts if count]


def describe_ui_spec(spec: UiSpec, found: References, changes: int = 0, routes: int = 0) -> str:
    """``UI spec: 5 screens (4 existing, 1 new), 1 without an image, 3 assumptions`` or
    ``no UI: <reason>``. ``changes`` counts what changed since the last spec,
    ``routes`` the routes that weren't found."""
    if spec.no_ui is None:
        first = f"UI spec: {_plural(len(spec.screens), 'screen')}"
        by_status = Counter(screen.status for screen in spec.screens)
        if by_status:
            counts = [f"{by_status[s]} {s}" for s in get_args(Status) if by_status[s]]
            first += f" ({', '.join(counts)})"
    else:
        reason = one_line(spec.no_ui)
        cut = reason[: MAX_REASON - 1] + "…" if len(reason) > MAX_REASON else reason
        first = f"no UI: {cut}"
    return ", ".join([first, *_to_check(spec, found, changes, routes)])


def ui_spec_warning(settings: Project, workspace: Path) -> list[PlanProblem]:
    """One warning when the draft, as it is now, has something the user should look at."""
    path = workspace / UI_SPEC_FILE
    if not settings.context.ui_spec:
        return []
    try:
        data = path.read_bytes()
        spec = parse_ui_spec(data.decode("utf-8")).spec
        if spec is None:
            return []
        found = reference_files(settings)
        routes = len(route_problems(settings, spec, repo_files(settings)))
    except (OSError, UnicodeDecodeError, PlannerError):
        return []
    changes = len(recorded_changes(workspace, data))
    if not _to_check(spec, found, changes, routes):
        return []
    summary = describe_ui_spec(spec, found, changes, routes)
    return [PlanProblem("ui_spec", (), f"{summary}. Check {path}")]


# --- the answer -------------------------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    text: str
    images: tuple[ImageNote, ...]
    errors: tuple[str, ...]
    changes: tuple[str, ...] = ()
    routes: tuple[RouteNote, ...] = ()


def _block(text: str, tag: str) -> str | None:
    """The last ``<tag>`` block, without a code fence around all of it."""
    end = text.rfind(f"</{tag}>")
    start = text.rfind(f"<{tag}>", 0, end) if end >= 0 else -1
    if start < 0:
        return None
    block = text[start + len(tag) + 2 : end].strip()
    fence = _FENCE_RE.match(block)
    return fence[1] if fence else block


def _image_notes(text: str, sent: Sequence[str]) -> tuple[tuple[ImageNote, ...], list[str]]:
    """The ``<images>`` block, and what is wrong with it: one entry per image sent."""
    block = _block(text, "images")
    if block is None:
        return (), ["no <images> block in the final message"] if sent else []
    try:
        notes = _IMAGES.validate_json(block)
    except ValidationError as exc:
        return (), [
            f"<images> {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
    listed = [note.file for note in notes]
    errors = [f"<images>: no entry for {file}" for file in sent if file not in listed]
    for file in dict.fromkeys(listed):
        if file not in sent:
            errors.append(f"<images>: {one_line(file)[:MAX_SHOWS]!r} is not a reference image")
        elif listed.count(file) > 1:
            errors.append(f"<images>: {file} has more than one entry")
    return notes, errors


def check_answer(
    final_text: str,
    sent: Sequence[str],
    unopened: Collection[str] = (),
    *,
    files: Collection[str] = (),
    routes: Sequence[str] = (),
    previous: UiSpec | None = None,
    final: bool = False,
) -> Answer:
    """The final message's spec and images with every problem in them. ``sent`` are the
    images the agent got, ``unopened`` those it should have opened with Read but didn't,
    ``files`` the repository's tracked files, ``routes`` those it got, ``previous`` the last
    spec. In the ``final`` answer a screen that is gone is only a change."""
    # Half a surrogate pair can't be written to a file.
    final_text = final_text.encode("utf-8", "replace").decode("utf-8").replace("\r\n", "\n")
    notes, errors = _image_notes(final_text, sent)
    errors += [f"{file} was never opened with Read: open every image" for file in unopened]
    block = _block(final_text, "ui_spec")
    parsed = parse_ui_spec(block + "\n") if block is not None else None
    spec = parsed.spec if parsed is not None else None
    said: tuple[RouteNote, ...] = ()
    if routes:
        said, wrong = read_routes(_block(final_text, "routes"), routes, spec)
        errors += wrong
    changes: tuple[str, ...] = ()
    if previous is not None and spec is not None:
        found = compare_specs(previous, spec, files, [r.route for r in said if r.reason])
        changes = tuple(change.text for change in found)
        errors += [
            f"{change.text}: add it with its id, or say in <routes> why its route is no screen"
            for change in found
            if change.unexplained and not final
        ]
    if parsed is None:
        return Answer("", notes, (*errors, "no <ui_spec> block in the final message"))
    text = f"{block}\n"
    errors += [p.message for p in parsed.problems if p.level == "error"]
    if spec is not None:
        errors += [p.message for p in check_references(spec, sent) if p.level == "error"]
        errors += [p.message for p in check_sources(spec, files)]
        if spec.no_ui is None and all(s.name != "Assumptions" for s in spec.shared):
            errors.append("the file has no '## Assumptions' section")
        used = {ref.path: screen.id for screen in spec.screens for ref in screen.references}
        for note in notes:
            if note.file not in sent:
                continue
            if note.unused and note.file in used:
                errors.append(
                    f"{note.file} is a reference of screen '{used[note.file]}' and has a reason "
                    "in 'unused': it can't be both"
                )
            elif not note.unused and note.file not in used:
                errors.append(
                    f"no screen uses {note.file}: make it its screen's reference, or say in "
                    "'unused' why no screen uses it"
                )
    return Answer(text, notes, tuple(errors), changes, said)


class _Listener:
    """What one run's events say: its last message, and the files it opened with Read."""

    def __init__(self) -> None:
        self.message = ""
        self.reads: dict[str, str] = {}

    def __call__(self, event: AgentEvent) -> None:
        if isinstance(event, Message):
            self.message = event.text
        elif isinstance(event, ToolCall) and event.name == "Read":
            try:
                path = json.loads(event.input_summary)["file_path"]
            except (ValueError, KeyError, TypeError):
                return
            if isinstance(path, str):
                self.reads[event.id] = path
        elif isinstance(event, ToolResult) and event.is_error:
            self.reads.pop(event.id, None)

    def unopened(self, policy: AgentPolicy) -> list[str]:
        opened = {(policy.worktree / path).resolve() for path in self.reads.values()}
        return [
            image.relative_to(policy.worktree).as_posix()
            for image in policy.images
            if image.resolve() not in opened
        ]


# --- the run ----------------------------------------------------------------------------


def author_ui_spec(
    settings: Project,
    runner: AgentRunner,
    task: str,
    *,
    home: Path,
    cancel: threading.Event,
    template_description: str | None = None,
    code_map: str | None = None,
    override_dir: Path | None = None,
    on_raw: RawCallback | None = None,
    previous: UiSpec | None = None,
) -> UiSpecResult:
    """Run the design agent on ``task``. ``previous`` is the last spec (untrusted): the agent
    gets only its decisions, and code compares the answer with it. Raises
    PlannerError before it starts (an image that can't be sent, repo settings the backend
    can't override) and whatever ``runner.run`` raises then; everything after that is in
    the result."""
    policy, found = design_policy(settings, home)
    if refused := repo_settings_refusal(runner, settings.repo_path):
        raise PlannerError(refused)
    files = repo_files(settings)
    routes = found_routes(settings, files)
    listed = [found.route for found in routes[:MAX_ROUTES]]
    earlier = None
    if previous is not None:
        earlier = earlier_decisions(settings, previous, files, [r.route for r in routes])
    attached = reads_with_shell(runner.name)  # Codex gets the images with the prompt
    limit = settings.agents.budget_per_ticket
    cap = limit.tokens if limit is not None else None
    results: list[RunResult] = []
    errors: tuple[str, ...] = ()

    def finish(error: str | None, answer: Answer | None = None) -> UiSpecResult:
        costs = [r.cost_micro_usd for r in results if r.cost_micro_usd is not None]
        return UiSpecResult(
            outcome=results[-1].outcome,
            error=error,
            text=answer.text if answer else None,
            images=answer.images if answer else (),
            changes=answer.changes if answer else (),
            routes=answer.routes if answer else (),
            attempts=len(results),
            input_tokens=sum(r.input_tokens for r in results),
            output_tokens=sum(r.output_tokens for r in results),
            cache_read_tokens=sum(r.cache_read_tokens for r in results),
            cost_micro_usd=sum(costs) if costs else None,
        )

    final: list[str] = []

    def capture(message: dict[str, Any]) -> None:
        if message.get("type") == "result" and isinstance(message.get("result"), str):
            final.append(message["result"])
        if on_raw is not None:
            on_raw(message)

    for attempt in range(ATTEMPTS):
        used = sum(
            weighted_tokens(r.input_tokens, r.output_tokens, r.cache_read_tokens) for r in results
        )
        if cap is not None and used >= cap:
            return finish(f"design run: budget used up: {used:,} of {cap:,} weighted tokens")
        final.clear()
        heard = _Listener()
        prompt = render_ui_spec_prompt(
            task,
            template_description=template_description,
            code_map=code_map,
            code_map_chars=settings.context.code_map_chars,
            has_images=bool(found.images),
            previous_errors=errors,
            override_dir=override_dir,
            shell_reads=attached,
            ui_files=[path for path, _ in files.ui],
            routes_found=[(found.route, found.files) for found in routes],
            earlier_decisions=earlier,
        )
        left = None if cap is None else cap - used
        try:
            result = runner.run(
                prompt,
                policy,
                Budget(max_turns=UI_SPEC_MAX_TURNS, max_usd=None, max_tokens=left),
                on_event=heard,
                on_raw=capture,
                cancel=cancel,
            )
        except PolicyError as exc:  # an image changed since it was checked
            raise PlannerError(str(exc)) from exc
        results.append(result)
        if result.outcome is not Outcome.COMPLETED:
            error = f"design run ended: {result.outcome.value}"
            error += f": {result.error}" if result.error else ""
            if found.images and result.outcome is Outcome.ERROR:
                count = _plural(len(found.images), "reference image")
                error += f" ({count} sent; the model may not support images)"
            return finish(error)
        # The full text: RunResult.summary keeps only its end, and Codex sends no result.
        text = final[-1] if final else heard.message or result.summary
        answer = check_answer(
            text,
            found.images,
            () if attached else heard.unopened(policy),
            files=files.tracked,
            routes=listed,
            previous=previous,
            final=attempt == ATTEMPTS - 1,
        )
        if any(note.shows is None for note in answer.images):
            return finish(
                f"the planner's model {result.model or runner.name} can't read the reference "
                "images: choose another model for the planner, or remove the images from "
                f"{settings.context.ui_references_dir}"
            )
        if not answer.errors:
            return finish(None, answer)
        errors = answer.errors
    return finish("design run's UI spec is invalid: " + "; ".join(errors))
