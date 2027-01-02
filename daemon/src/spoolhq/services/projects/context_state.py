"""What ``CONTEXT.md`` is worth: nothing yet, a text that waits for the user, or a confirmed one.

An existing project can have its first text drafted from the code (T141). The draft waits in
the workspace, with a mark beside it (``description.py``), and the user confirms it. See
``docs/planner.md#describing-an-existing-project``.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from spoolhq.services.git import CommitFiles, GitError, branch_sha
from spoolhq.services.notes import is_notes_path, notes_home
from spoolhq.services.projects.change import change_plan
from spoolhq.services.projects.description import (
    Claim,
    FeatureText,
    Mark,
    drop_mark,
    read_mark,
    text_hash,
    write_mark,
)
from spoolhq.services.projects.errors import ProjectError
from spoolhq.services.projects.files import edit_lock
from spoolhq.services.projects.folders import CONTEXT_FILE, in_plan_dir
from spoolhq.services.projects.model import Project
from spoolhq.services.projects.plan import Plan, is_starter, open_plan, plan_in
from spoolhq.services.projects.workspace import load_project

ContextState = Literal["missing", "unconfirmed", "confirmed"]
MESSAGE = "docs: describe the project"
DESCRIBED = "This text says what the project does today. Add a feature for something new"
HAS_TEMPLATE = "The project was made from a template, so there was no code to describe"
NO_CODE = "The default branch has no code to describe yet"
CONFIRMED = "CONTEXT.md is confirmed already. Change it in the Spec tab"
WOULD_REPLACE = "CONTEXT.md has a text of yours, which a new draft would replace"


@dataclass(frozen=True)
class ContextStatus:
    """Everything the CLI and the app show about ``CONTEXT.md``."""

    state: ContextState
    offered: bool
    """SpoolHQ can draft it from the code."""
    described: bool
    """It says what exists, so no plan can be made from it."""
    edited: bool
    """It has a text that a new draft would take from the user."""
    commit: str | None
    """The commit that was described."""
    unconfirmed: tuple[Claim, ...]
    """What only the documentation says; empty once the text is confirmed."""
    shortened: tuple[FeatureText, ...]
    """The features that lost a part of their text to fit, in full; empty once confirmed."""
    left_out: tuple[FeatureText, ...]
    """Those that didn't fit at all, likewise."""
    commits_to: str | None
    """The branch that Confirm commits it to; None when it commits nothing."""
    pushes: bool
    planner_backend: str
    planner_model: str | None
    planner_effort: str | None
    """What a draft would use; None is the backend's own default."""


@dataclass(frozen=True)
class Drafted:
    text: str
    commit: str
    unconfirmed: tuple[Claim, ...]
    shortened: tuple[FeatureText, ...] = ()
    left_out: tuple[FeatureText, ...] = ()


@lru_cache(maxsize=64)
def _has_code(repo: Path, commit: str, acceptance_dir: str) -> bool:
    """Whether ``commit`` has a file that SpoolHQ didn't put there."""
    files = CommitFiles(repo, commit)
    home = notes_home(files)
    own = ("docs/ui/", f"{acceptance_dir.strip('/')}/")
    return any(
        not (in_plan_dir(path) or path.startswith(own) or is_notes_path(path, home))
        for path in files.files()
    )


def _exists(settings: Project) -> bool:
    """The project was there before SpoolHQ: no template, and its default branch has files."""
    return settings.template is None and has_code(settings)


def has_code(settings: Project) -> bool:
    """Whether the default branch has a file that SpoolHQ didn't put there."""
    repo = settings.repo_path
    try:
        commit = branch_sha(repo, settings.default_branch)
        return commit is not None and _has_code(repo, commit, settings.gates.acceptance_dir)
    except GitError:
        return False


def text_now(plan: Plan) -> bytes:
    try:
        return plan.read_spec()
    except FileNotFoundError:
        return b""


def _state(plan: Plan, settings: Project) -> ContextState:
    if is_starter(text_now(plan).decode("utf-8", "replace"), settings.name):
        return "missing"
    if plan.spec_unconfirmed or (plan.spec_is_draft and _exists(settings)):
        return "unconfirmed"
    return "confirmed"


def context_state(name: str, *, projects_dir: Path) -> ContextState:
    """``unconfirmed``: drafted from the code, or written by the user in an existing project
    whose plan is in the repository, and not committed there yet. ProjectError when the project
    can't be read."""
    return context_status(name, projects_dir=projects_dir).state


def context_status(name: str, *, projects_dir: Path) -> ContextStatus:
    settings = load_project(name, projects_dir=projects_dir)
    plan = open_plan(name, projects_dir=projects_dir)
    mark, state = read_mark(plan.run_data), _state(plan, settings)
    waits = state == "unconfirmed"
    ours = mark is not None and plan.spec_unconfirmed
    waiting = mark if waits and ours else None
    return ContextStatus(
        state=state,
        offered=state != "confirmed" and _exists(settings),
        described=state != "missing" and plan.spec_described,
        edited=waits and not (ours and mark and mark.text == text_hash(text_now(plan))),
        commit=mark.commit or None if mark is not None and state != "missing" else None,
        unconfirmed=tuple(waiting.unconfirmed) if waiting else (),
        shortened=tuple(waiting.shortened) if waiting else (),
        left_out=tuple(waiting.left_out) if waiting else (),
        commits_to=settings.default_branch if waits and plan.in_repository else None,
        pushes=waits and plan.in_repository and settings.git.remote is not None,
        planner_backend=settings.agents.backend_for("planner"),
        planner_model=settings.agents.model_for("planner")[0],
        planner_effort=settings.agents.effort_for("planner"),
    )


def check_plannable(name: str, *, projects_dir: Path) -> None:
    """ProjectError when ``CONTEXT.md`` describes what exists: a plan would build it again."""
    if context_status(name, projects_dir=projects_dir).described:
        raise ProjectError(DESCRIBED)


def check_describable(settings: Project, *, projects_dir: Path, replace: bool) -> None:
    """ProjectError with the reason unless a draft is offered. A text that the user wrote or
    changed is only drafted over with ``replace``."""
    status = context_status(settings.name, projects_dir=projects_dir)
    if not status.offered:
        if settings.template is not None:
            raise ProjectError(HAS_TEMPLATE)
        raise ProjectError(CONFIRMED if status.state == "confirmed" else NO_CODE)
    if status.edited and not replace:
        raise ProjectError(WOULD_REPLACE)


def confirm_context(name: str, *, projects_dir: Path) -> None:
    """The user read ``CONTEXT.md`` and it is right. With the plan in the repository that
    commits it. ProjectError, with nothing marked, when there is no text or the commit fails.
    Nothing happens when it is confirmed already. The caller holds the edit lock."""
    settings = load_project(name, projects_dir=projects_dir)
    plan = open_plan(name, projects_dir=projects_dir)
    state = _state(plan, settings)
    if state == "missing":
        raise ProjectError("CONTEXT.md is empty, so there is nothing to confirm")
    ours = plan.spec_described
    if state == "unconfirmed" and plan.in_repository:
        files = {CONTEXT_FILE: text_now(plan)}
        change_plan(name, plan, files, MESSAGE, remote=settings.git.remote)
    mark = read_mark(plan.run_data)
    if mark is not None and not mark.confirmed and ours:
        done = {"confirmed": True, "unconfirmed": [], "shortened": [], "left_out": []}
        write_mark(plan.run_data, mark.model_copy(update=done))
    plan_in(plan.run_data).drop_spec_draft()


def keep_description(name: str, drafted: Drafted, before: bytes, *, projects_dir: Path) -> bool:
    """Put the draft into the workspace, where it waits for the user. False, with nothing
    changed, when ``CONTEXT.md`` isn't ``before`` any more or was confirmed meanwhile."""
    plan = open_plan(name, projects_dir=projects_dir)
    with edit_lock(plan.run_data):
        if text_now(plan) != before or context_state(name, projects_dir=projects_dir) == (
            "confirmed"
        ):
            return False
        old = read_mark(plan.run_data)
        mark = Mark(
            confirmed=False,
            commit=drafted.commit,
            text=text_hash(drafted.text.encode("utf-8")),
            unconfirmed=list(drafted.unconfirmed),
            shortened=list(drafted.shortened),
            left_out=list(drafted.left_out),
        )
        write_mark(plan.run_data, mark)  # first: the text never lies there without it
        try:
            plan.write_spec(drafted.text)
        except BaseException:
            write_mark(plan.run_data, old) if old else drop_mark(plan.run_data)
            raise
    return True
