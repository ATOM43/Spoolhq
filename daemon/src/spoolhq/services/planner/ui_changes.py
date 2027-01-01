"""The design run of one feature: what it starts from, what it may answer, and the spec that
comes out.

The agent answers only with the sections that the feature adds or changes, and
``uispec.merge_spec`` puts them into the approved spec. Code decides everything by the
sections' names and fields, never by prose. The brief, ``CONTEXT.md``, the committed spec and
the answer are untrusted.
"""

import threading
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, TypeAdapter, ValidationError

from spoolhq.services.agents import AgentRunner, reads_with_shell
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.planner.model import one_line
from spoolhq.services.planner.screens import builds_screens
from spoolhq.services.planner.ui_answer import (
    Answer,
    block_of,
    clean,
    image_notes,
    image_use,
    not_opened,
)
from spoolhq.services.planner.ui_claims import repo_files
from spoolhq.services.planner.ui_present import PresentUi, UiWork
from spoolhq.services.planner.ui_prompts import present_spec_block, render_ui_changes_prompt
from spoolhq.services.planner.ui_routes import FoundRoute, found_routes
from spoolhq.services.planner.ui_spec import (
    UiSpecResult,
    design_policy,
    plural,
    reference_files,
    run_design,
)
from spoolhq.services.projects import Project
from spoolhq.services.tickets import Ticket
from spoolhq.services.uispec import (
    Merged,
    Problem,
    UiSpec,
    check_references,
    check_sources,
    compare_specs,
    covered,
    merge_spec,
    parse_ui_spec,
    quote,
    screen_file,
    section_ids,
)

MAX_REASON = 200


@dataclass(frozen=True)
class WriteAgain:
    """A part of the present spec that can't be used as it is."""

    screen: str | None
    """None for the shell."""
    reason: str
    may_go: bool = False
    """No source file of it is there any more."""


@dataclass(frozen=True)
class InWork:
    """What open approved tickets build now: the tickets' ids by screen, and for the shell."""

    screens: Mapping[str, tuple[str, ...]]
    shell: tuple[str, ...] = ()


@dataclass(frozen=True)
class FeatureStart:
    """What a feature's design run starts from, next to the brief and the code."""

    feature: str
    present: PresentUi
    spec: UiSpec
    again: tuple[WriteAgain, ...]
    in_work: InWork
    images: frozenset[str]
    """Every reference image that exists."""
    routes: tuple[FoundRoute, ...]
    """Those that no screen has."""

    def inputs(self) -> list[object]:
        """What of it counts for using a draft again."""
        again = [[part.screen, part.reason, part.may_go] for part in self.again]
        return [self.present.digest, again, dict(self.in_work.screens), self.in_work.shell]


def in_work(tickets: Sequence[Ticket]) -> InWork:
    """Drafts and finished tickets don't count, and a bug's tickets build no screen."""
    screens: dict[str, list[str]] = defaultdict(list)
    open_ = [t for t in tickets if t.meta.status not in ("draft", "done") and builds_screens(t)]
    for ticket in open_:
        for screen in ticket.meta.screens:
            screens[screen].append(ticket.id)
    shell = tuple(ticket.id for ticket in open_ if ticket.meta.ui_shell)
    return InWork({screen: tuple(ids) for screen, ids in sorted(screens.items())}, shell)


def _write_again(
    present: PresentUi, spec: UiSpec, images: Collection[str], files: Collection[str]
) -> tuple[WriteAgain, ...]:
    """The screens whose file can't be used, and every part that names a file that is gone."""
    reasons: dict[str, list[str]] = defaultdict(list)
    for problem in (*check_sources(spec, files), *check_references(spec, images)):
        if problem.level == "error":
            reasons[problem.section].append(problem.why)
    found = []
    if why := reasons.get("Shell"):
        found.append(WriteAgain(None, "; ".join(why)))
    for screen in spec.screens:
        path = screen_file(screen.id)
        if path in present.wrong:
            found.append(WriteAgain(screen.id, f"{path}: {present.wrong[path]}", may_go=True))
        elif why := reasons.get(f"screen '{screen.id}'"):
            there = any(source.path in files for source in screen.sources)
            found.append(WriteAgain(screen.id, "; ".join(why), may_go=not there))
    return tuple(found)


def feature_start(
    settings: Project, feature: str, present: PresentUi, spec: UiSpec, tickets: Sequence[Ticket]
) -> FeatureStart:
    """Raises PlannerError when the repository can't be read."""
    files = repo_files(settings)
    images = frozenset(reference_files(settings).images)
    again = _write_again(present, spec, images, files.tracked)
    routes = tuple(
        found
        for found in found_routes(settings, files)
        if not any(covered(screen.route, [found.route]) for screen in spec.screens)
    )
    return FeatureStart(feature, present, spec, again, in_work(tickets), images, routes)


# --- a screen that is still in work -----------------------------------------------------


def _and(names: Sequence[str]) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last


def still_built(feature: str, screens: Collection[str], shell: bool, work: InWork) -> str | None:
    """Why planning waits when the feature touches what another ticket still builds."""
    found = [
        (f"the screen {quote(screen)}", work.screens[screen])
        for screen in screens
        if screen in work.screens
    ]
    found += [("the shell", work.shell)] if shell and work.shell else []
    if not found:
        return None
    each = [
        f"{what}, which {_and(ids)} still build{'s' if len(ids) == 1 else ''}"
        for what, ids in found
    ]
    tickets = list(dict.fromkeys(ticket_id for _, ids in found for ticket_id in ids))
    are = "is" if len(tickets) == 1 else "are"
    changes = "; and ".join(each)
    return f"{feature} changes {changes}. Plan {feature} once {_and(tickets)} {are} done"


# --- the answer -------------------------------------------------------------------------


def _reason(value: str) -> str:
    value = one_line(value)
    if not value or len(value) > MAX_REASON:
        raise ValueError(f"must have 1 to {MAX_REASON} characters, not {len(value)}")
    return value


class GoneNote(BaseModel):
    """A screen that isn't there any more."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: str
    reason: Annotated[str, AfterValidator(_reason)]


_GONE = TypeAdapter(tuple[GoneNote, ...])


def _read_gone(text: str) -> tuple[tuple[GoneNote, ...], list[str]]:
    block = block_of(text, "gone")
    if block is None:
        return (), []
    try:
        return _GONE.validate_json(block), []
    except ValidationError as exc:
        return (), [
            f"<gone> {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]


def _gone_errors(gone: Sequence[GoneNote], again: Sequence[WriteAgain]) -> list[str]:
    parts = {part.screen: part for part in again}
    errors = []
    for note in gone:
        where = f"<gone>: screen {quote(note.id)}"
        if (part := parts.get(note.id)) is None:
            errors.append(f"{where} isn't in <write_again>")
        elif not part.may_go:
            errors.append(f"{where} still has a source file, so it isn't gone")
    return errors


def _problem_text(problem: Problem) -> str:
    """Without the line: it is the one of the whole spec, which the agent doesn't see."""
    return f"{problem.section}: {problem.why}" if problem.section else problem.message


def _changes(start: FeatureStart, spec: UiSpec, files: Collection[str]) -> tuple[str, ...]:
    """What is different in ``spec``. A screen whose file couldn't be used has nothing to
    compare with."""
    unusable = {s.id for s in start.spec.screens if screen_file(s.id) in start.present.wrong}

    def usable(one: UiSpec) -> UiSpec:
        return replace(one, screens=tuple(s for s in one.screens if s.id not in unusable))

    found = compare_specs(usable(start.spec), usable(spec), files)
    there = {screen.id for screen in spec.screens}
    return (
        *(change.text for change in found),
        *(
            f"screen {quote(i)} is {'written again' if i in there else 'gone'}"
            for i in sorted(unusable)
        ),
    )


def _merged_answer(
    start: FeatureStart,
    block: str,
    gone: Collection[str],
    notes: Sequence[Any],
    sent: Sequence[str],
    files: Collection[str],
) -> Answer:
    merged: Merged = merge_spec(
        start.spec,
        block + "\n",
        again=[part.screen for part in start.again if part.screen is not None],
        shell_again=any(part.screen is None for part in start.again),
        gone=gone,
    )
    errors = list(merged.errors)
    if not (merged.screens or merged.shell or gone or _has_section(block)):
        errors.append("<ui_changes> has no section: answer with <no_screens> and the reason")
    parsed = parse_ui_spec(merged.text, reachable=merged.screens)
    problems = list(parsed.problems)
    if (spec := parsed.spec) is not None:
        problems += check_references(spec, start.images)
        problems += check_sources(spec, files)
        errors += image_use(notes, sent, spec)
    errors += [_problem_text(p) for p in problems if p.level == "error"]
    said = []
    if merged.dropped:
        said.append(
            f"the {plural(merged.dropped, 'oldest assumption')} left the UI spec, to keep the "
            "shared sections within their limit"
        )
    return Answer(
        merged.text,
        tuple(notes),
        tuple(dict.fromkeys(errors)),
        _changes(start, spec, files) if spec is not None else (),
        notes=tuple(said),
        work=UiWork(
            start.feature,
            start.present.commit,
            start.present.digest,
            merged.screens,
            merged.shell,
            tuple(gone),
            merged.assumptions,
        ),
    )


def _has_section(block: str) -> bool:
    """Whether the answer has any section at all."""
    return any(line.lstrip(" ").startswith("## ") for line in block.split("\n"))


def check_changes(
    final_text: str,
    start: FeatureStart,
    sent: Sequence[str] = (),
    unopened: Collection[str] = (),
    *,
    files: Collection[str] = (),
) -> Answer:
    """The final message as the whole spec, with every problem in it. ``sent`` are the images
    the agent got and ``files`` the repository's tracked files. An answer that touches what is
    still in work has only ``stop``."""
    text = clean(final_text)
    block, none = block_of(text, "ui_changes"), block_of(text, "no_screens")
    gone, gone_errors = _read_gone(text) if block is not None else ((), [])
    if block is not None:
        screens, shell = section_ids(block)
        touched = dict.fromkeys((*screens, *(note.id for note in gone)))
        if stop := still_built(start.feature, [*touched], shell, start.in_work):
            return Answer("", (), (), stop=stop)
    notes, errors = image_notes(text, sent)
    errors += not_opened(unopened)
    if block is not None and none is not None:
        errors.append("both <ui_changes> and <no_screens>: answer with one of the two")
    elif block is not None:
        errors += [*gone_errors, *_gone_errors(gone, start.again)]
        answer = _merged_answer(start, block, [note.id for note in gone], notes, sent, files)
        return replace(answer, errors=(*errors, *answer.errors))
    elif none is not None:
        errors += image_use(notes, sent, None)
        try:
            return Answer("", notes, tuple(errors), no_screens=_reason(none))
        except ValueError as exc:
            errors.append(f"the reason in <no_screens> {exc}")
    else:
        errors.append("no <ui_changes> and no <no_screens> block in the final message")
    return Answer("", notes, tuple(errors))


# --- the run ----------------------------------------------------------------------------


def author_ui_changes(
    settings: Project,
    runner: AgentRunner,
    start: FeatureStart,
    task: str,
    product: str,
    *,
    home: Path,
    cancel: threading.Event,
    template_description: str | None = None,
    code_map: str | None = None,
    override_dir: Path | None = None,
    on_raw: RawCallback | None = None,
    on_event: EventCallback | None = None,
    on_retry: Callable[[], None] | None = None,
    image_notes: Sequence[Mapping[str, str]] = (),
) -> UiSpecResult:
    """Run the design agent on a feature's brief, ``task``. Its result is the whole spec, or the
    reason why no screen changes. Raises like ``author_ui_spec``."""
    policy, found = design_policy(settings, home, start.present.images, start.feature)
    files = repo_files(settings)
    stubs = [s.id for s in start.spec.screens if screen_file(s.id) in start.present.wrong]
    block = present_spec_block(start.spec, stubs)
    again = [
        {
            **({"section": "Shell"} if part.screen is None else {"screen": part.screen}),
            "reason": part.reason,
            "gone": "allowed" if part.may_go else "not allowed",
        }
        for part in start.again
    ]
    working: list[Mapping[str, Any]] = [
        {"screen": screen, "tickets": ids} for screen, ids in start.in_work.screens.items()
    ]
    if start.in_work.shell:
        working.append({"section": "Shell", "tickets": start.in_work.shell})

    def render(errors: Sequence[str]) -> str:
        return render_ui_changes_prompt(
            task,
            product,
            block,
            template_description=template_description,
            code_map=code_map,
            code_map_chars=settings.context.code_map_chars,
            has_images=bool(found.images),
            previous_errors=errors,
            override_dir=override_dir,
            shell_reads=reads_with_shell(runner.name),
            ui_files=[path for path, _ in files.ui],
            routes_found=[(route.route, route.files) for route in start.routes],
            write_again=again,
            in_work=working,
            image_notes=image_notes,
        )

    def check(text: str, unopened: Sequence[str], _final: bool) -> Answer:
        return check_changes(text, start, found.images, unopened, files=files.tracked)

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
