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
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

from spoolhq.core.ids import BRIEF_ID_RE, brief_kind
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
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.planner.ui_answer import Answer, ImageNote, check_answer
from spoolhq.services.planner.ui_claims import (
    earlier_decisions,
    repo_files,
)
from spoolhq.services.planner.ui_present import UiWork
from spoolhq.services.planner.ui_prompts import render_ui_spec_prompt
from spoolhq.services.planner.ui_routes import MAX_ROUTES, RouteNote, found_routes
from spoolhq.services.projects import Project
from spoolhq.services.uispec import UiSpec

UI_SPEC_MAX_TURNS = 60
ATTEMPTS = 2
IMAGE_ENDINGS = (".png", ".jpg", ".jpeg")
MAX_LISTED = 10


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
    notes: tuple[str, ...]
    work: UiWork | None
    """For a feature: its part of the spec. None when the whole spec was written."""
    no_screens: str | None
    """For a feature: why it changes no screen. Then there is no ``text`` and no ``error``."""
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


def is_others(image: str, brief: str | None) -> bool:
    """Whether the image isn't for a run about ``brief``, None for the whole product: its name
    says that it is another one's (``F02-list.png``). A bug's is only for that bug, which gets no
    other image."""
    start, hyphen, _ = PurePosixPath(image).name.partition("-")
    owner = start if hyphen and BRIEF_ID_RE.fullmatch(start) else None
    if owner == brief or owner is None:
        return owner is None and brief is not None and brief_kind(brief) == "bug"
    return brief is not None or brief_kind(owner) == "bug"


def design_policy(
    settings: Project, home: Path, known: Collection[str] = (), feature: str | None = None
) -> tuple[AgentPolicy, References]:
    """The planner's read-only policy with the reference images, without those ``known`` from
    the present spec and those that ``is_others`` rules out for ``feature``, and the images it
    has; raises PlannerError for an image that may not reach an agent, or too many."""
    policy = AgentPolicy.read_only_for(settings.repo_path, home, role="planner")
    try:
        found = reference_files(settings)
        images = [i for i in found.images if i not in known and not is_others(i, feature)]
        found = replace(found, images=tuple(images))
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


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


# --- the run ----------------------------------------------------------------------------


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


def _hear(listener: _Listener, also: EventCallback | None, event: AgentEvent) -> None:
    listener(event)
    if also is not None:
        also(event)


def run_design(
    settings: Project,
    runner: AgentRunner,
    policy: AgentPolicy,
    render: Callable[[Sequence[str]], str],
    check: Callable[[str, Sequence[str], bool], Answer],
    *,
    cancel: threading.Event,
    on_raw: RawCallback | None,
    on_event: EventCallback | None,
    on_retry: Callable[[], None] | None,
) -> UiSpecResult:
    """The agent's run, and a second one with the errors of the first. ``render`` makes the
    prompt with them; ``check`` reads the final message, with the images that weren't opened and
    whether it is the last attempt."""
    if refused := repo_settings_refusal(runner, settings.repo_path):
        raise PlannerError(refused)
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
            text=answer.text if answer and answer.no_screens is None else None,
            images=answer.images if answer else (),
            changes=answer.changes if answer else (),
            routes=answer.routes if answer else (),
            notes=answer.notes if answer else (),
            work=answer.work if answer else None,
            no_screens=answer.no_screens if answer else None,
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
        if attempt > 0 and on_retry is not None:
            on_retry()
        final.clear()
        heard = _Listener()
        prompt = render(errors)
        left = None if cap is None else cap - used
        try:
            result = runner.run(
                prompt,
                policy,
                Budget(max_turns=UI_SPEC_MAX_TURNS, max_usd=None, max_tokens=left),
                on_event=partial(_hear, heard, on_event),
                on_raw=capture,
                cancel=cancel,
            )
        except PolicyError as exc:  # an image changed since it was checked
            raise PlannerError(str(exc)) from exc
        results.append(result)
        if result.outcome is not Outcome.COMPLETED:
            error = f"design run ended: {result.outcome.value}"
            error += f": {result.error}" if result.error else ""
            if policy.images and result.outcome is Outcome.ERROR:
                count = plural(len(policy.images), "reference image")
                error += f" ({count} sent; the model may not support images)"
            return finish(error)
        # The full text: RunResult.summary keeps only its end, and Codex sends no result.
        text = final[-1] if final else heard.message or result.summary
        unopened = () if attached else heard.unopened(policy)
        answer = check(text, unopened, attempt == ATTEMPTS - 1)
        if answer.stop is not None:
            return finish(answer.stop)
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
    on_event: EventCallback | None = None,
    on_retry: Callable[[], None] | None = None,
    previous: UiSpec | None = None,
    image_notes: Sequence[Mapping[str, str]] = (),
    product: str | None = None,
    feature: str | None = None,
) -> UiSpecResult:
    """Run the design agent on ``task``, with ``product`` beside it when that is the brief of
    ``feature``. ``image_notes`` is what the user says about the images. ``previous`` is the last
    spec (untrusted): the agent gets only its decisions, and code compares the answer with it.
    ``on_retry`` is called before an invalid answer is asked again. Raises PlannerError before it
    starts (an image that can't be sent, repo settings the backend can't override) and whatever
    ``runner.run`` raises then; everything after that is in the result."""
    policy, found = design_policy(settings, home, feature=feature)
    files = repo_files(settings)
    routes = found_routes(settings, files)
    listed = [found.route for found in routes[:MAX_ROUTES]]
    earlier = None
    if previous is not None:
        earlier = earlier_decisions(settings, previous, files, [r.route for r in routes])

    def render(errors: Sequence[str]) -> str:
        return render_ui_spec_prompt(
            task,
            template_description=template_description,
            code_map=code_map,
            code_map_chars=settings.context.code_map_chars,
            has_images=bool(found.images),
            previous_errors=errors,
            override_dir=override_dir,
            shell_reads=reads_with_shell(runner.name),
            ui_files=[path for path, _ in files.ui],
            routes_found=[(found.route, found.files) for found in routes],
            earlier_decisions=earlier,
            image_notes=image_notes,
            product=product,
        )

    def check(text: str, unopened: Sequence[str], final: bool) -> Answer:
        return check_answer(
            text,
            found.images,
            unopened,
            files=files.tracked,
            routes=listed,
            previous=previous,
            final=final,
        )

    return run_design(
        settings,
        runner,
        policy,
        render,
        check,
        cancel=cancel,
        on_raw=on_raw,
        on_event=on_event,
        on_retry=on_retry,
    )
