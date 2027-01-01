"""The plan moves from the repository back to this machine."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from spoolhq.services.git import run_git
from spoolhq.services.git.commit_folder import LINK, SUBMODULE, tree_entries
from spoolhq.services.moving.files import (
    NEW_COPY,
    check_name,
    copy_aside,
    drop_copies,
    drop_new_copy,
    keep_copy,
    own_path,
    place_files,
    read_own,
)
from spoolhq.services.moving.job import (
    Job,
    MoveRefused,
    catch_up,
    check_checkout,
    check_foreign,
    check_tickets,
)
from spoolhq.services.projects import Plan, Project, change_plan, load_project, plan_in, yaml_io
from spoolhq.services.projects.committed import CommittedPlan, read_commit, read_committed
from spoolhq.services.projects.confirmed import CHECK_FIRST, CONFIRMED_FILE, is_confirmed
from spoolhq.services.projects.cut import join_settings
from spoolhq.services.projects.errors import FILE_NAME, PLAN_DIR
from spoolhq.services.projects.folders import CONTEXT_FILE, FEATURES_DIR
from spoolhq.services.projects.open_move import end_move, write_move
from spoolhq.services.projects.plan import CONTEXT_TEMPLATE, is_starter, same_text
from spoolhq.services.projects.two_files import load
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.tickets import (
    STATE_FILE,
    TicketListing,
    approved_path,
    briefs_of,
    render_on_machine,
    tickets_of,
)

MESSAGE = "docs: move SpoolHQ's plan out of the repository"


@dataclass(frozen=True)
class Found:
    project: Project
    plan: Plan
    listing: TicketListing
    gone: bool
    """The default branch has no plan any more; this one is from its history."""


def look(job: Job) -> Found:
    """What would move. Raises when something can't be read or is being worked on."""
    plan = plan_in(job.run_data)
    if plan.place is None or plan.place.repo is None:
        raise MoveRefused(f"{FILE_NAME}: repo: names no folder to read the plan from")
    repo, branch = plan.place.repo, plan.place.branch
    now = read_committed(repo, branch)
    gone = not (now.files or now.refused)
    plan = plan.at(_last_plan(job, plan, now) if gone else now)
    if plan.committed is not None and (refused := plan.committed.refusals()):
        raise MoveRefused("\n".join([*refused, "Repair it in the repository, then move the plan"]))
    local = yaml_io.to_plain(yaml_io.read(own_path(job.run_data, FILE_NAME)))
    project = load(job.name, local if isinstance(local, dict) else {}, plan)
    listing = tickets_of(plan)
    check_tickets(listing, briefs_of(plan))
    if not gone:
        entries = tree_entries(repo, now.commit, PLAN_DIR)
        if links := sorted(p for p, entry in entries.items() if entry.mode in (LINK, SUBMODULE)):
            raise MoveRefused(
                f"{links[0]!r} is a link or a submodule, and SpoolHQ doesn't touch those. "
                "Remove it from the repository first"
            )
    return Found(project, plan, listing, gone)


def _last_plan(job: Job, plan: Plan, now: CommittedPlan) -> CommittedPlan:
    """The plan as the last commit that had one has it. What is done says today's history."""
    assert plan.place is not None and plan.place.repo is not None  # noqa: S101 - see look
    repo = plan.place.repo
    args = ["rev-list", "-1", "--parents", now.commit, "--", PLAN_DIR]
    for parent in run_git(args, repo).check().stdout.split()[1:]:
        last = read_commit(repo, parent)
        if last.files or last.refused:
            return replace(now, files=last.files, refused=last.refused)
    raise MoveRefused(
        f"{plan.place.branch} never had a plan in {PLAN_DIR}/. If you want to start without one, "
        f"remove `plan: repository` from {job.run_data / FILE_NAME}"
    )


def new_files(job: Job, found: Found) -> dict[str, str]:
    """The plan's files on this machine: path in ``.spoolhq/`` → text."""
    committed = found.plan.committed
    assert committed is not None  # noqa: S101 - look put it there
    files = {
        path: (committed.read(path) or b"").decode("utf-8")
        for path in committed.files
        if path != FILE_NAME
    }
    for ticket in found.listing.tickets:
        if (path := approved_path(ticket.file_name)) in files:
            check_name(path)
            files[path] = render_on_machine(ticket)
    for path in (p for p in files if p.startswith(f"{FEATURES_DIR}/")):
        check_name(path)
    draft = read_own(job.run_data, CONTEXT_FILE)
    if CONTEXT_FILE not in files:
        if draft is None:
            files[CONTEXT_FILE] = CONTEXT_TEMPLATE.format(name=job.name)
    elif draft is not None and not same_text(draft, files[CONTEXT_FILE].encode("utf-8")):
        if not is_starter(draft.decode("utf-8", "replace"), job.name):
            raise MoveRefused(
                f"Your draft of the spec, {job.run_data / CONTEXT_FILE}, would be overwritten. "
                "Approve it or remove it, then move the plan"
            )
    return files


def check(job: Job, found: Found) -> dict[str, str]:
    """Everything that refuses the move without asking the remote; the files to write."""
    if not found.gone:
        check_checkout(found.project)
    return new_files(job, found)


def run(job: Job) -> None:
    if job.moved:
        project = load_project(job.name, projects_dir=job.projects_dir)
        _commit(job, project)
        _finish(job)
        return
    if job.opened is not None:  # copies of a move that was cut short, which count as nothing
        drop_copies(job.name, job.run_data, job.opened.files)
    found = look(job)
    check(job, found)
    if found.project.git.remote is not None:
        catch_up(found.project)
        found = look(job)
    files = check(job, found)
    committed = found.plan.committed
    assert committed is not None  # noqa: S101 - look put it there
    path = own_path(job.run_data, FILE_NAME)
    before = path.read_bytes()
    shared = (committed.read(FILE_NAME) or b"").decode("utf-8")
    joined = join_settings(before.decode("utf-8"), shared)
    undo: list[Callable[[], object]] = [lambda: end_move(job.run_data)]
    try:
        write_move(job.run_data, "machine", committed.files)
        undo.append(lambda: drop_new_copy(job.run_data))
        copies = {f"{PLAN_DIR}/{name}": data for name, data in committed.files.items()}
        copy_aside(job.run_data, {FILE_NAME: before, **copies})
        undo.append(place_files(job.run_data, files))
        if not is_confirmed(job.name, found.plan):
            undo.append(lambda: (job.run_data / CHECK_FIRST).unlink(missing_ok=True))
            own_path(job.run_data, CHECK_FIRST).touch()
        undo.append(lambda: path.write_bytes(before))
        write_atomic(path, joined)  # the moment of the move
        if not found.gone:
            _commit(job, found.project, committed)
    except Exception:
        for step in reversed(undo):
            step()
        raise
    _finish(job)


def _commit(job: Job, project: Project, seen: CommittedPlan | None = None) -> None:
    """Remove ``.spoolhq/`` from the default branch, unless it is gone. ``seen`` is the plan
    that is on this machine now; None: the open move knows it."""
    if seen is None:
        if project.git.remote is not None:
            catch_up(project)
        seen = read_committed(project.repo_path, project.default_branch)
        if seen.files and job.opened is not None:
            check_foreign(seen.files, job.opened, {})
    known = seen

    def rest() -> dict[str, bytes | None]:
        """What isn't the plan's, too; not a file of the plan that this machine doesn't have."""
        now = read_committed(project.repo_path, project.default_branch)
        if new := sorted({*now.files, *now.refused} - {*known.files}):
            raise MoveRefused(
                f"{PLAN_DIR}/{new[0]} was added to the repository meanwhile. Move the plan again"
            )
        return dict.fromkeys(tree_entries(project.repo_path, now.commit, PLAN_DIR))

    change_plan(
        job.name,
        job.plan_at(project, known),
        dict.fromkeys(known.files),
        MESSAGE,
        remote=project.git.remote,
        also=rest,
    )


def _finish(job: Job) -> None:
    if (job.run_data / NEW_COPY).exists():
        keep_copy(job.run_data)
    (job.run_data / STATE_FILE).unlink(missing_ok=True)
    if not (job.run_data / CHECK_FIRST).exists():
        (job.run_data / CONFIRMED_FILE).unlink(missing_ok=True)
    end_move(job.run_data)
