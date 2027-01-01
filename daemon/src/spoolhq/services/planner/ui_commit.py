"""The UI spec of a draft plan at its approval: what is wrong with it, what approving
commits to the default branch, and the commits.

``check_ui`` reads only, for the overview, the CLI and the approval alike; ``commit_ui``
writes. ``UI.md``, the committed files and the image names are untrusted: paths are built
from checked screen ids, and ``commit_files`` refuses links.
"""

import hashlib
import json
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.agents.images import SIGNATURES
from spoolhq.services.git import (
    GitError,
    branch_sha,
    checked_out,
    commit_files,
    commit_on,
    commit_paths,
    ensure_clean,
    ensure_no_operation_in_progress,
    publish,
    run_git,
    take_back,
    unstage,
)
from spoolhq.services.planner.model import PlannerError
from spoolhq.services.planner.screens import screen_warnings, unknown_screens
from spoolhq.services.planner.store import PLAN_FILE
from spoolhq.services.planner.ui_claims import RECORD_FILE, UI_SPEC_FILE, read_record
from spoolhq.services.planner.ui_present import (
    UiWork,
    committed_ui,
    our_files,
    read_work,
    spec_digest,
    with_edits,
)
from spoolhq.services.planner.ui_spec import IMAGE_ENDINGS, plural
from spoolhq.services.planner.ui_spec_view import read_ui_spec
from spoolhq.services.projects import Project
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket
from spoolhq.services.uispec import (
    SCREENS_DIR,
    UiSpec,
    is_ours,
    join_spec,
    keep_unchanged,
    parse_ui_spec,
    split_spec,
)

IMAGES_MESSAGE = "docs: add UI reference images"
SPEC_MESSAGE = "docs: UI spec for the approved plan"
IMAGES, SPEC = "the UI reference images", "the UI spec"
COMMITTED = "The UI spec is already committed"
CHANGED = "The UI spec changed since {0} was planned. Plan it again"


class UiFilesError(PlannerError):
    """The spec can't be committed as it is; the message says what to change."""


@dataclass(frozen=True)
class UiCommit:
    """What approving commits for the UI."""

    spec: bool
    """Whether a file of the spec changes."""
    images: tuple[str, ...]
    """The untracked reference images it adds."""
    folder: str
    """Where the images are."""


@dataclass(frozen=True)
class UiCheck:
    """A draft plan's UI spec as it is now; all empty for a plan without one."""

    problems: tuple[PlanProblem, ...] = ()
    """What blocks approval."""
    warnings: tuple[PlanProblem, ...] = ()
    spec: UiSpec | None = None
    """What approving commits; None without a UI or with a problem in the file."""
    commit: UiCommit | None = None
    """None when approving commits nothing."""
    work: UiWork | None = None
    """For a feature: its part of ``spec``."""


# --- what is committed now --------------------------------------------------------------


@dataclass(frozen=True)
class _Files:
    base: str | None
    """The default branch's commit they were compared with."""
    wanted: dict[str, str]
    changes: dict[str, bytes | None]
    """What to write, and as None what to delete."""


def _files(settings: Project, spec: UiSpec, work: UiWork | None) -> _Files:
    """The spec's files against the default branch. Of a feature's spec every file that it
    doesn't change stays as it is there. Raises UiFilesError and GitError."""
    repo, branch = settings.repo_path, settings.default_branch
    base = branch_sha(repo, branch)
    there = committed_ui(repo, base) if base else {}
    ours = our_files(there)
    if work is None or work.screens is None:
        wanted = split_spec(spec, ours)
    else:  # its draft has every description already
        wanted = keep_unchanged(split_spec(spec, {}), ours)
    if taken := [path for path in wanted if path in there and path not in ours]:
        raise UiFilesError(
            f"{', '.join(taken)} on {branch} isn't SpoolHQ's, and the UI spec goes there."
            " Move it and commit that, or set context.ui_spec to false"
        )
    changes: dict[str, bytes | None] = {
        path: text.encode("utf-8") for path, text in wanted.items() if ours.get(path) != text
    }
    changes |= dict.fromkeys(path for path in ours if path not in wanted)
    # Without a change it is committed already, by an approval that stopped after that.
    if work is not None and changes and spec_digest(ours) != work.present:
        raise UiFilesError(CHANGED.format(work.feature))
    # Only a description kept from a committed file can be wrong here.
    joined = parse_ui_spec(join_spec(wanted), reachable=())
    if errors := [p.message for p in joined.problems if p.level == "error"]:
        raise UiFilesError(
            f"A description kept from {SCREENS_DIR} on {branch} doesn't fit: {errors[0]}."
            " Fix its file"
        )
    return _Files(base, wanted, changes)


def _digest(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _edited(settings: Project, workspace: Path, files: _Files) -> list[PlanProblem]:
    """A warning for each committed file that isn't as SpoolHQ wrote it and that approving
    changes."""
    recorded = read_record(workspace).get("committed")
    if not isinstance(recorded, dict) or files.base is None:
        return []
    there = committed_ui(settings.repo_path, files.base)
    return [
        PlanProblem(
            "ui_spec_edited",
            (),
            f"{path} was changed after SpoolHQ wrote it. Approving "
            + ("deletes it" if data is None else "replaces it"),
        )
        for path, data in files.changes.items()
        if path in recorded and recorded[path] != _digest(there.get(path))
    ]


def _new_images(settings: Project) -> tuple[str, ...]:
    """The untracked, not ignored PNG and JPEG files in the reference folder, while the
    default branch is checked out. Raises GitError and OSError."""
    repo, folder = settings.repo_path, settings.context.ui_references_dir
    if not checked_out(repo, settings.default_branch):
        return ()
    args = ["ls-files", "--others", "--exclude-standard", "-z", "--", folder]
    listed = run_git(["--literal-pathspecs", *args], repo).check().stdout.split("\0")
    return tuple(
        sorted(p for p in listed if p.lower().endswith(IMAGE_ENDINGS) and _is_image(repo / p))
    )


def _is_image(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as file:
        return file.read(8).startswith(tuple(SIGNATURES.values()))


# --- the check --------------------------------------------------------------------------


def drafted_with_ui(workspace: Path, tickets: Sequence[Ticket]) -> list[str] | None:
    """The tickets that were done when the waiting draft plan was made with a UI spec; None
    when no such plan waits."""
    if all(ticket.meta.status != "draft" for ticket in tickets):
        return None
    try:
        done = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))["ui_spec"]["done"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return done if isinstance(done, list) else None


def drafted_work(workspace: Path) -> UiWork | None:
    """The feature's part of the UI spec that the waiting plan was made with."""
    try:
        plan = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
        return read_work(plan["ui_spec"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_draft_spec(settings: Project, workspace: Path) -> tuple[UiSpec | None, list[str]]:
    """``UI.md`` and its errors."""
    try:
        (workspace / UI_SPEC_FILE).read_bytes().decode("utf-8")  # the view replaces bad bytes
        view = read_ui_spec(settings, workspace)
    except FileNotFoundError:
        view = None
    except PlannerError as exc:
        return None, [str(exc)]
    except (OSError, UnicodeDecodeError) as exc:
        return None, [f"cannot read it: {exc}"]
    if view is None:
        return None, ["the file is missing or empty"]
    return view.spec, [problem.message for problem in view.problems]


def _invalid(message: str) -> PlanProblem:
    return PlanProblem("ui_spec_invalid", (), message)


def check_ui(settings: Project, workspace: Path, tickets: Sequence[Ticket]) -> UiCheck:
    """The UI spec of a draft made with one, and the drafts' screens, against ``UI.md`` and
    the repository as they are now. Empty for any other plan, and when it is turned off."""
    done = drafted_with_ui(workspace, tickets) if settings.context.ui_spec else None
    if done is None:
        return UiCheck()
    spec, errors = read_draft_spec(settings, workspace)
    problems: list[PlanProblem] = []
    if errors:
        more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
        fix = "Fix it, or generate the plan again"
        problems.append(_invalid(f"{UI_SPEC_FILE} has errors: {errors[0]}{more}. {fix}"))
    if spec is None:
        return UiCheck(tuple(problems))
    try:
        work = with_edits(settings, drafted_work(workspace), spec)
    except PlannerError as exc:
        return UiCheck((*problems, _invalid(str(exc))))
    problems += unknown_screens(tickets, spec)
    warnings = screen_warnings(tickets, work.narrow(spec) if work else spec, done)
    if errors or spec.no_ui is not None:
        return UiCheck(tuple(problems), tuple(warnings))
    commit = None
    try:
        files, images = _files(settings, spec, work), _new_images(settings)
        if work is None:  # a feature starts from what the user wrote there
            warnings += _edited(settings, workspace, files)
        if files.changes or images:
            commit = UiCommit(bool(files.changes), images, settings.context.ui_references_dir)
    except UiFilesError as exc:
        problems.append(_invalid(str(exc)))
    except (GitError, OSError) as exc:
        problems.append(_invalid(f"The UI spec can't be compared with the repository: {exc}"))
    return UiCheck(tuple(problems), tuple(warnings), spec, commit, work)


# --- the commits ------------------------------------------------------------------------


def _commit_images(settings: Project, images: Sequence[str]) -> str:
    """Commit them in the checkout, where they are; taken back when the push fails."""
    repo, branch, remote = settings.repo_path, settings.default_branch, settings.git.remote

    def commit(base: str | None) -> str:
        ensure_no_operation_in_progress(repo)
        ensure_clean(repo, besides=images)
        try:
            sha = commit_paths(repo, images, IMAGES_MESSAGE)
        except GitError:
            unstage(repo, "HEAD", images)
            raise
        if remote is None or base is None:
            return sha
        try:
            publish(repo, remote, branch, sha, base, IMAGES)
        except GitError as exc:
            try:
                take_back(repo, branch, sha, images)
            except GitError as error:
                left = f"{branch} still has the commit {sha[:7]}: {error}"
                raise PlannerError(f"{exc}; it couldn't be taken back, and {left}") from exc
            raise
        return sha

    try:
        return commit_on(repo, branch, remote, commit, IMAGES, besides=images)
    except GitError as exc:
        if remote is None:
            raise
        raise PlannerError(f"{exc}. Nothing changed") from exc


def spec_changes(settings: Project, ui: UiCheck) -> dict[str, bytes | None]:
    """The spec's files that differ from the default branch as it is now, for a commit that
    has more than them. Raises UiFilesError and GitError."""
    return _files(settings, ui.spec, ui.work).changes if ui.spec is not None else {}


def commit_new_images(settings: Project, report: Callable[[str], None]) -> bool:
    """Commit the new reference images, if there are any. PlannerError when it can't."""
    try:
        images = _new_images(settings)
        if images:
            _report_images(settings, images, _commit_images(settings, images), report)
    except (GitError, OSError, PlannerError) as exc:
        raise PlannerError(f"cannot commit the UI spec: {exc}") from exc
    return bool(images)


def _report_images(
    settings: Project, images: Sequence[str], sha: str, report: Callable[[str], None]
) -> None:
    folder = settings.context.ui_references_dir
    report(f"committed {plural(len(images), 'image')} from {folder} ({sha[:7]})")


def record_committed(
    settings: Project, workspace: Path, at: str | None, wanted: Collection[str] | None = None
) -> None:
    """Remember the hashes of the spec's files as git stored them in ``at``, which can change
    line endings; without ``wanted`` of every file that is SpoolHQ's. And the draft's, which
    has nothing to lose any more. Raises GitError and OSError."""
    there = committed_ui(settings.repo_path, at) if at else {}
    if wanted is None:
        wanted = [path for path, text in there.items() if text is not None and is_ours(text)]
    record = read_record(workspace)
    record["committed"] = {path: _digest(there.get(path)) for path in wanted}
    draft = workspace / UI_SPEC_FILE
    if draft.is_file():
        record["approved"] = hashlib.sha256(draft.read_bytes()).hexdigest()
    (workspace / RECORD_FILE).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    write_atomic(workspace / RECORD_FILE, text)


def _commit_spec(
    settings: Project, spec: UiSpec, work: UiWork | None
) -> tuple[str | None, str | None, _Files]:
    """The new commit, None without a change; the commit that has the files; and the files."""
    repo, branch, remote = settings.repo_path, settings.default_branch, settings.git.remote

    def commit(_base: str | None) -> tuple[str | None, str | None, _Files]:
        files = _files(settings, spec, work)  # compared with what is there now
        if not files.changes:
            return None, files.base, files
        sha = commit_files(
            repo, branch, files.changes, SPEC_MESSAGE, base=files.base, remote=remote, what=SPEC
        )
        return sha, sha or files.base, files

    return commit_on(repo, branch, remote, commit, SPEC)


def commit_ui(
    settings: Project,
    workspace: Path,
    spec: UiSpec,
    report: Callable[[str], None],
    work: UiWork | None = None,
) -> None:
    """Commit the new reference images, then the spec's files, and record their hashes.
    ``report`` gets a line per commit. Raises PlannerError, which says what is committed
    already."""
    done = ""
    try:
        if images := _new_images(settings):
            sha = _commit_images(settings, images)
            done = ". The reference images are already committed"
            _report_images(settings, images, sha, report)
        new, at, files = _commit_spec(settings, spec, work)
        if new is not None:
            report(f"committed the UI spec to docs/ui ({new[:7]})")
        done = f". {COMMITTED}"
        record_committed(settings, workspace, at, files.wanted)
    except (GitError, OSError, PlannerError) as exc:
        raise PlannerError(f"cannot commit the UI spec: {exc}{done}") from exc
