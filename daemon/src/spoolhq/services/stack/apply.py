"""``apply_stack()``: the chosen template goes into the repository and ``project.yaml``, all
of it or nothing. A new stack only gets its commands and ``setup.json``. With the plan in the
repository only the template's files go there here; ``stack_files`` are the rest, for the
commit that has the approved tickets.

It works in the user's checkout, on the default branch. Every refusal comes before the
first write, and every change records how to take it back before the next one starts.
"""

import logging
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

import spoolhq
from spoolhq.services.git import (
    BranchMovedError,
    GitError,
    branch_sha,
    commit_on,
    commit_paths,
    publish,
    run_git,
    unstage,
)
from spoolhq.services.projects import (
    Plan,
    ProjectError,
    open_plan,
    run_data_dir,
    save_project,
    shared_change,
)
from spoolhq.services.projects.errors import FILE_NAME
from spoolhq.services.projects.folders import SETUP_NAME, TEMPLATE_FILE
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.stack.choice import (
    PlannedStack,
    StackError,
    template_message,
    tracked_files,
)
from spoolhq.services.stack.setup import SETUP_FILE, Setup
from spoolhq.services.templates import TemplateError, check_safe, open_template, render

logger = logging.getLogger(__name__)

IGNORE_FILE = ".gitignore"
Undo = list[tuple[str, Callable[[], object]]]
"""What each change was made to, and how to take it back; undone from the end."""
REFUSALS = (GitError, TemplateError, ProjectError, OSError)
"""What stops a template from being applied."""


def cannot_apply(
    stack: PlannedStack, exc: BaseException, state: str = "nothing changed"
) -> StackError:
    return StackError(f"cannot apply {stack.label}; {state}: {exc}")


def is_link(path: Path) -> bool:
    return path.is_symlink() or os.path.isjunction(path)


def _merged_ignore(repo: Path, name: str, template: bytes) -> bytes | None:
    """The user's file with the template's missing lines after it; None if none is."""
    path = repo / name
    if is_link(path):
        raise StackError(f"{name} is a link")
    if run_git(["diff", "--quiet", "HEAD", "--", name], repo).returncode != 0:
        raise StackError(f"{name} has uncommitted changes; commit them first")
    mine = path.read_bytes()
    seen = {line.rstrip() for line in mine.splitlines()}
    missing: list[bytes] = []
    for line in (raw.rstrip() for raw in template.splitlines()):
        if line and line not in seen:
            seen.add(line)
            missing.append(line)
    if not missing:
        return None
    end = b"\r\n" if b"\r\n" in mine else b"\n"
    start = mine if not mine or mine.endswith(b"\n") else mine + end
    return start + end.join(missing) + end


def _changes(rendered: Path, repo: Path) -> tuple[dict[str, Path], dict[str, bytes]]:
    """The template's files to add, and the ``.gitignore`` files to rewrite. StackError
    names whatever is in the way."""
    tracked = set(tracked_files(repo))
    new: dict[str, Path] = {}
    ignores: dict[str, bytes] = {}
    for source in sorted(path for path in rendered.rglob("*") if path.is_file()):
        relative = PurePosixPath(source.relative_to(rendered).as_posix())
        name = str(relative)
        for parent in list(relative.parents)[-2::-1]:
            folder = repo / parent
            if is_link(folder):
                raise StackError(f"{parent} is a link, so {name} can't be written there")
            if folder.exists() and not folder.is_dir():
                raise StackError(f"{parent} is in the way: it is a file")
        if name in tracked:  # the user's, also when it is deleted but not committed
            if relative.name == IGNORE_FILE:
                merged = _merged_ignore(repo, name, source.read_bytes())
                if merged is not None:
                    ignores[name] = merged
        elif os.path.lexists(repo / name):
            raise StackError(f"{name} is in the way: git doesn't track it. Commit or move it")
        else:
            new[name] = source
    return new, ignores


def add_file(repo: Path, name: str, source: Path, undo: Undo) -> None:
    target = repo / name
    for folder in reversed(target.relative_to(repo).parents[:-1]):
        if not (repo / folder).exists():
            (repo / folder).mkdir()
            undo.append((str(folder), (repo / folder).rmdir))
    with target.open("xb") as handle:  # never through a link that appeared since
        undo.append((name, target.unlink))
        handle.write(source.read_bytes())
    shutil.copymode(source, target)


def _restore(path: Path) -> tuple[str, Callable[[], object]]:
    """How to put ``path`` back as it is now."""
    before = path.read_bytes() if path.exists() else None
    if before is None:
        return path.name, lambda: path.unlink(missing_ok=True)
    return path.name, lambda: path.write_bytes(before)


@contextmanager
def template_changes(
    stack: PlannedStack,
) -> Iterator[tuple[dict[str, Path], dict[str, bytes]]]:
    """``_changes`` of the chosen template; the files to add are there until the block ends."""
    name = stack.choice.template or ""
    with tempfile.TemporaryDirectory(prefix="spoolhq-stack-", ignore_cleanup_errors=True) as tmp:
        rendered = Path(tmp) / "project"
        with open_template(name) as template:
            check_safe(template.root, template.label)
            render(template, rendered, stack.settings.name)
        yield _changes(rendered, stack.settings.repo_path)


def _add_template(stack: PlannedStack, undo: Undo) -> None:
    """Commit the template's files, on the remote's default branch when there is one. Starts
    over when that moved; nothing else is in ``undo`` yet."""
    repo, branch = stack.settings.repo_path, stack.settings.default_branch
    remote, what = stack.settings.git.remote, "the template's files"

    def commit(base: str | None) -> None:
        try:
            _commit_template(stack, undo, remote, what)
        except BranchMovedError as exc:
            if left := _take_back(undo):
                undo.extend((name, _stays) for name in left)  # so that the error names them
                raise GitError(str(exc)) from exc
            raise

    commit_on(repo, branch, remote, commit, what)


def _stays() -> None:
    raise GitError("it can't be taken back")


def _commit_template(stack: PlannedStack, undo: Undo, remote: str | None, what: str) -> None:
    repo, branch = stack.settings.repo_path, stack.settings.default_branch
    with template_changes(stack) as (new, ignores):
        for path, source in new.items():
            add_file(repo, path, source, undo)
    for path, data in ignores.items():
        undo.append(_restore(repo / path))
        (repo / path).write_bytes(data)
    old = branch_sha(repo, branch)
    if old is None:
        raise StackError(f"{branch} has no commit")
    paths = [*new, *ignores]
    if paths:
        undo.append(("git's index", lambda: unstage(repo, old, paths)))
        message = template_message(stack.choice.template or "") + spoolhq.__version__
        commit = commit_paths(repo, paths, message)
        back = ["update-ref", f"refs/heads/{branch}", f"{commit}^", commit]
        undo.append((branch, lambda: run_git(back, repo).check()))
        if remote is not None:
            publish(repo, remote, branch, commit, old, what)
            undo.append((f"{branch} on GitHub", _stays))


def _setup(stack: PlannedStack, ticket: str | None) -> Setup | None:
    new = stack.choice.stack
    existing = stack.choice.code is not None
    return Setup.of(new, ticket, existing=existing) if new and ticket else None


def stack_files(stack: PlannedStack, setup_ticket: str | None, plan: Plan) -> dict[str, bytes]:
    """What approving ``stack`` changes in a plan in the repository, for ``change_plan``."""
    files = shared_change(stack.settings, plan)
    if stack.description is not None:
        files[TEMPLATE_FILE] = stack.description.encode("utf-8")
    if (setup := _setup(stack, setup_ticket)) is not None:
        files[SETUP_NAME] = setup.as_text().encode("utf-8")
    return files


def _apply(stack: PlannedStack, setup: Setup | None, projects_dir: Path, undo: Undo) -> None:
    if stack.choice.template is not None:
        _add_template(stack, undo)
    workspace = run_data_dir(stack.settings.name, projects_dir)
    plan = open_plan(stack.settings.name, projects_dir=projects_dir)
    if plan.in_repository:
        return
    undo.append((FILE_NAME, plan.keep_settings()))
    save_project(stack.settings, projects_dir=projects_dir)
    if stack.description is not None:
        undo.append(_restore(workspace / TEMPLATE_FILE))
        write_atomic(workspace / TEMPLATE_FILE, stack.description)
    if setup is not None:
        undo.append(_restore(workspace / SETUP_FILE))
        write_atomic(workspace / SETUP_FILE, setup.as_text())


def _take_back(undo: Undo) -> list[str]:
    """Undo every change, the last one first, and empty ``undo``; what couldn't be undone."""
    left = []
    while undo:
        name, step = undo.pop()
        try:
            step()
        except (OSError, GitError) as exc:
            logger.warning("couldn't undo a change", extra={"changed": name, "error": str(exc)})
            left.append(name)
    return left


@contextmanager
def apply_stack(
    stack: PlannedStack, *, setup_ticket: str | None = None, projects_dir: Path
) -> Iterator[None]:
    """Apply ``stack``, then run the block. When either fails, the repository,
    ``project.yaml``, ``TEMPLATE.md`` and ``setup.json`` are put back. ``setup_ticket`` is
    the ticket that sets a new stack up. The caller holds the project's edit
    lock and has checked ``can_choose``. Raises StackError saying what failed."""
    undo: Undo = []
    try:
        _apply(stack, _setup(stack, setup_ticket), projects_dir, undo)
        yield
    except BaseException as exc:
        left = _take_back(undo)
        if left or isinstance(exc, REFUSALS):
            state = f"couldn't put back {', '.join(left)}" if left else "nothing changed"
            raise cannot_apply(stack, exc, state) from exc
        raise
