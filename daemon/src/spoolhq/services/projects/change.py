"""Changing a plan in the repository: every change is one commit on the default branch.

``change_plan`` is the only way. It never writes into the user's checkout: ``commit_on`` and
``commit_files`` make the commit beside it and push it first when there is a remote. The
commit is read again as a plan before the branch moves, so one that SpoolHQ couldn't load
never lands. See ``docs/project-yaml.md``.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

from spoolhq.services.git import GitError, commit_files, commit_on
from spoolhq.services.projects.committed import CommittedPlan, read_commit, with_files
from spoolhq.services.projects.confirmed import (
    confirm_own_change,
    confirm_own_commands,
    is_confirmed,
)
from spoolhq.services.projects.errors import PLAN_DIR, ProjectError
from spoolhq.services.projects.plan import Plan, same_text
from spoolhq.services.projects.two_files import shared_problems

WHAT = "the plan"
Files = Mapping[str, bytes | None]
"""Path in ``.spoolhq/`` → content; None deletes the file."""


def _fine(_plan: Plan) -> None:
    pass


def _place(plan: Plan) -> tuple[Path, str]:
    if plan.place is None or plan.place.repo is None:
        raise ProjectError("the plan is not in the repository")
    return plan.place.repo, plan.place.branch


def _was_confirmed(name: str, plan: Plan) -> bool:
    try:
        return is_confirmed(name, plan)
    except ProjectError:  # someone broke the settings, and this change may repair them
        return False


def _check(name: str, plan: Plan, committed: CommittedPlan, check: Callable[[Plan], None]) -> None:
    """Refuse a plan that couldn't be loaded; ``check`` looks at the tickets."""
    changed = plan.at(committed)
    if problems := shared_problems(name, changed):
        raise ProjectError("SpoolHQ couldn't read the changed plan again: " + "; ".join(problems))
    check(changed)


def check_change(
    name: str, plan: Plan, files: Files, *, check: Callable[[Plan], None] = _fine
) -> None:
    """What ``change_plan`` checks of the result, without a commit."""
    repo, _ = _place(plan)
    if plan.committed is not None:
        _check(name, plan, with_files(repo, plan.committed, files), check)


def change_plan(
    name: str,
    plan: Plan,
    files: Files,
    message: str,
    *,
    remote: str | None,
    seen: Files | None = None,
    check: Callable[[Plan], None] = _fine,
    also: Callable[[], dict[str, bytes | None]] = dict,
) -> str | None:
    """Commit ``files`` with ``message``, which holds no text of the plan; the new commit, or
    None when nothing changes.

    ``seen`` is what the user's version of each file was made from, by default what ``plan``
    has. A file that is something else by now is refused, so no one's change is lost. ``also``
    gives files outside ``.spoolhq/`` for the same commit. Both are looked at again for every
    commit the branch moves to. Raises ProjectError, or what ``check`` and ``also`` raise; then
    nothing changed. What the user had confirmed before stays confirmed with their change.
    """
    repo, branch = _place(plan)
    there = plan.committed.files if plan.committed is not None else {}
    before = {path: (there if seen is None else seen).get(path) for path in files}

    confirmed = False
    last: str | None = None

    def commit(base: str | None) -> str | None:
        nonlocal confirmed, last
        last = base
        confirmed = base is not None and _was_confirmed(name, plan.at(read_commit(repo, base)))
        now = read_commit(repo, base).files if base is not None else {}
        for path, data in files.items():
            if now.get(path) != before[path] and not same_text(now.get(path), data):
                raise ProjectError(
                    f"{PLAN_DIR}/{path} was changed in the repository meanwhile; reload it"
                )
        wanted: dict[str, bytes | None] = {
            f"{PLAN_DIR}/{path}": data
            for path, data in files.items()
            if data is not None or path in now
        }
        wanted |= also()
        if not wanted:
            return None
        return commit_files(
            repo,
            branch,
            wanted,
            message,
            base=base,
            remote=remote,
            what=WHAT,
            check=lambda sha: _check(name, plan, read_commit(repo, sha), check),
        )

    try:
        sha = commit_on(repo, branch, remote, commit, WHAT)
        if sha is not None and confirmed:
            confirm_own_change(name, plan.at(read_commit(repo, sha)))
        elif sha is not None and last is not None:
            confirm_own_commands(
                name, plan.at(read_commit(repo, last)), plan.at(read_commit(repo, sha))
            )
    except GitError as exc:
        raise ProjectError(f"cannot change the plan: {exc}") from exc
    return sha
