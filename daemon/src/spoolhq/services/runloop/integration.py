"""Local integration: an approved run becomes one commit on the local default branch.

``LocalIntegrator`` merges the current main into the run's worktree, reruns the gates
if that brought anything, stages the squash on top of main there and asks the merge
policy (``approval.decide``): a ticket that needs a person waits for ``spool run
approve``. Otherwise it commits the squash (with the notes SpoolHQ writes), then
fast-forwards main to it and tags it. main itself is only ever
fast-forwarded. Every step is written to the integration journal first, so
``recover_integrations`` can finish or undo an integration a crash cut off. The git
mechanics are ``services/git/integrate.py``. See ``docs/integration.md``.
"""

import dataclasses
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from spoolhq.services.gates import SandboxError
from spoolhq.services.git import (
    TAG_PREFIX,
    CommitFiles,
    DirtyRepoError,
    GitError,
    RepoNotReadyError,
    Worktree,
    WorktreeLinkError,
    WorktreeManager,
    advance,
    branch_sha,
    commit_message,
    commit_staged,
    conclude_merge,
    create_tag,
    default_branch_sha,
    ensure_main_ready,
    fetch,
    is_ancestor,
    is_junk,
    merge_in,
    operation_in_progress,
    remote_ref,
    restore_branch,
    stage,
    start_squash,
    tag_exists,
    tracked_in,
    undo_merge,
    unstage,
)
from spoolhq.services.notes import (
    Decision,
    NotesError,
    RunNote,
    mark_superseded,
    notes_home,
    notes_problems,
    write_notes,
)
from spoolhq.services.projects import PLAN_DIR, Project
from spoolhq.services.runloop.approval import approval_message, decide, read_artifact
from spoolhq.services.runloop.artifacts import stored_problems
from spoolhq.services.runloop.delivered import merged_meanwhile, publish_tags, set_status
from spoolhq.services.runloop.gitlink import check_worktree, sweep
from spoolhq.services.runloop.guards import refused_change
from spoolhq.services.runloop.integrator import IntegrationResult, IntegrationStatus
from spoolhq.services.runloop.kept import forget, remove
from spoolhq.services.runloop.model import Merged, RunContext
from spoolhq.services.runloop.policy import DeliveryMode, describe
from spoolhq.services.runloop.quality import record_merge, run_gates
from spoolhq.services.runloop.resolver import land_resolutions
from spoolhq.services.runs import (
    ArtifactName,
    EventKind,
    Integration,
    IntegrationState,
    RunLog,
    RunStatus,
    get_integration,
    last_integration,
    open_integrations,
    run_commits,
    set_integration_state,
    start_integration,
    utc_now,
)

logger = logging.getLogger(__name__)

MAX_TRIES = 3
NO_PROGRESS = "No progress note from the agent."
"""For a run whose note predates T45 (held or interrupted across the upgrade)."""
LISTED_FILES = 100
MOVED = "main kept moving during integration"

Checkpoint = Callable[[str], None]
"""Called with each journal state right after it is committed (tests crash there)."""


def tag_name(ticket_id: str) -> str:
    return f"{TAG_PREFIX}{ticket_id}"


def last_merged(run_log: RunLog) -> Merged | None:
    """The ticket the latest finished integration merged, with its commit and tag."""
    journal = last_integration(run_log)
    if journal is None or journal.commit_sha is None:
        return None
    return Merged(journal.ticket_id, journal.commit_sha, tag_name(journal.ticket_id))


def _hint(project: str, ticket_id: str) -> str:
    return f"run spool run integrate {project} {ticket_id}"


def waiting_message(project: Project, ticket_id: str, exc: RepoNotReadyError) -> str:
    if isinstance(exc, DirtyRepoError):
        return (
            f"main checkout has uncommitted changes in {project.repo_path}; commit or stash "
            f"them, then approve the ticket or {_hint(project.name, ticket_id)}:\n{exc.files}"
        )
    return f"{exc}; then {_hint(project.name, ticket_id)}"


def _result(status: IntegrationStatus, message: str = "") -> IntegrationResult:
    return IntegrationResult(status, message)


def _set_run(run_log: RunLog, run_id: int, status: RunStatus, reason: str | None = None) -> None:
    """Move the run to ``status``, reopening it first if a restart marked it interrupted."""
    run = run_log.get_run(run_id)
    if run.status is status:
        return
    if run.status is RunStatus.INTERRUPTED:
        run_log.reopen_run(run_id)
    elif run.status.is_terminal:
        return
    run_log.set_run_status(run_id, status, reason)


def finish(
    run_log: RunLog,
    manager: WorktreeManager,
    project: Project,
    projects_dir: Path,
    journal: Integration,
    branch: str | None,
) -> None:
    """After main advanced: tag, ticket and run ``done``, event ``integrate``, journal ``done``,
    then worktree and branch removed: what can't be removed never makes a merged ticket look
    unfinished. Every step is safe to repeat."""
    sha, tag = journal.commit_sha, tag_name(journal.ticket_id)
    if sha is None:
        raise ValueError(f"integration {journal.id} has no commit")
    create_tag(manager.repo, tag, sha)
    set_status(project.name, journal.ticket_id, "done", projects_dir=projects_dir)
    _set_run(run_log, journal.run_id, RunStatus.DONE)
    payload, window = {"commit": sha, "tag": tag}, project.gates.coverage_window
    record_merge(run_log, journal.run_id, journal.ticket_id, payload, window)
    set_integration_state(run_log, journal.id, IntegrationState.DONE)
    # Detached during the squash, so git can't name the branch; it is passed in.
    tid, path = journal.ticket_id, manager.path_for(journal.ticket_id)
    tree = Worktree(tid, branch, path, journal.main_sha, "") if branch is not None else tid
    remove(run_log, manager, journal.run_id, tree)
    forget(run_log, manager.repo, journal.ticket_id)


class LocalIntegrator:
    """The default integrator: merge, gate, squash, fast-forward, tag (see module doc)."""

    def __init__(
        self,
        *,
        clock: Callable[[], datetime] = utc_now,
        checkpoint: Checkpoint | None = None,
    ) -> None:
        self.clock = clock
        self.checkpoint = checkpoint

    def integrate(self, ctx: RunContext) -> IntegrationResult:
        for _ in range(MAX_TRIES):
            result = self._once(ctx)
            if result is not None:
                return result
        return _result(IntegrationStatus.FAILED, MOVED)

    def _state(
        self, ctx: RunContext, journal: Integration, state: IntegrationState, sha: str | None = None
    ) -> Integration:
        journal = set_integration_state(ctx.run_log, journal.id, state, commit_sha=sha)
        if self.checkpoint is not None:
            self.checkpoint(state.value)
        return journal

    def _abandon(self, ctx: RunContext, journal: Integration, *, restore: bool) -> None:
        if restore:
            restore_branch(ctx.worktree.path, ctx.worktree.branch)
        set_integration_state(ctx.run_log, journal.id, IntegrationState.ABANDONED)

    def _once(self, ctx: RunContext) -> IntegrationResult | None:
        """One try; None when main moved before it could be advanced."""
        project, tid = ctx.project, ctx.ticket_id
        repo, branch = project.repo_path, project.default_branch
        try:
            ensure_main_ready(repo, branch)
        except RepoNotReadyError as exc:
            return _result(IntegrationStatus.HELD, waiting_message(project, tid, exc))
        if tag_exists(repo, tag_name(tid)):
            if landed := self._landed(ctx):  # merged before something failed
                return landed
            message = f"tag {tag_name(tid)} already exists; delete it or rename the ticket"
            return _result(IntegrationStatus.FAILED, message)
        if early := self._prepare(ctx):
            return early
        if landed := self._landed(ctx):
            return landed
        if merged := merged_meanwhile(project, tid, ctx.projects_dir):
            return _result(IntegrationStatus.FAILED, merged)
        main_sha = default_branch_sha(repo, branch)
        journal = start_integration(ctx.run_log, ctx.run.id, tid, branch, main_sha)
        if self.checkpoint is not None:
            self.checkpoint(IntegrationState.MERGING.value)
        try:
            return self._steps(ctx, journal, main_sha)
        except Exception:
            # Neither main nor a remote has the commit yet: undo the half-built squash so a
            # retry starts clean.
            state = get_integration(ctx.run_log, journal.id).state
            undoable = state in (IntegrationState.MERGING, IntegrationState.COMMITTED)
            if undoable and branch_sha(repo, branch) == main_sha:
                try:
                    sweep(ctx)  # the gates may have been cut off
                except WorktreeLinkError:  # no git there, and the ticket blocks
                    self._abandon(ctx, journal, restore=False)
                    raise
                try:
                    self._abandon(ctx, journal, restore=True)
                except GitError:
                    logger.exception("cannot restore the worktree", extra={"ticket_id": tid})
            elif ctx.worktree.path.is_dir():  # merged maybe: a resume needs the branch to finish it
                try:
                    restore_branch(ctx.worktree.path, ctx.worktree.branch)
                except GitError:
                    logger.exception("cannot restore the worktree", extra={"ticket_id": tid})
            raise

    def _landed(self, ctx: RunContext) -> IntegrationResult | None:
        """Finish the run's last integration when its commit is in main, or in the remote's
        branch, after all: something failed after the merge, or git reported an error for a
        push that arrived, and only its answer was lost."""
        project = ctx.project
        if not (tried := run_commits(ctx.run_log, ctx.run.id)):
            return None
        journal, sha = tried[0], str(tried[0].commit_sha)
        branch = project.default_branch
        landed_in = branch if project.git.remote is None else remote_ref(branch)
        try:
            if not is_ancestor(project.repo_path, sha, landed_in):
                return None
        except GitError:  # git has cleaned the commit up, so it isn't there either
            return None
        return self._finish(ctx, journal, sha)

    def _steps(
        self, ctx: RunContext, journal: Integration, main_sha: str
    ) -> IntegrationResult | None:
        project, tid = ctx.project, ctx.ticket_id
        branch = project.default_branch
        path = ctx.worktree.path

        merged = merge_in(path, branch)
        if merged.changed:
            # Diffs for the reviewer are now relative to the main that was merged in.
            ctx.worktree = dataclasses.replace(ctx.worktree, base_sha=main_sha)
        if merged.conflicts:
            self._abandon(ctx, journal, restore=False)  # left mid-merge for the implementer
            return _result(
                IntegrationStatus.CONFLICT,
                f"merge conflict with main in: {', '.join(merged.conflicts)}",
            )
        if merged.changed:
            message = f"spool: merge {branch} into {ctx.worktree.branch}"
            conclude_merge(path, message, without=PLAN_DIR)
            approved = ctx.run_log.list_attempts(ctx.run.id)[-1]
            try:
                gate_run = run_gates(ctx, approved, f"{tid} · integrate", merging=True)
            except SandboxError:
                sweep(ctx)
                undo_merge(path)  # else the resumed integration finds main merged: no gates
                raise
            if not gate_run.passed:
                self._abandon(ctx, journal, restore=False)
                return _result(IntegrationStatus.GATES_FAILED, gate_run.failed_commands)

        changed = start_squash(path, main_sha)
        # A build-junk path that main already tracks is the project's own file: kept.
        tracked = tracked_in(path, main_sha, [p for p in changed if is_junk(p)])
        junk = [p for p in changed if is_junk(p) and p not in tracked]
        kept = [p for p in changed if p not in junk]
        if tracked:
            ctx.run_log.append_event(
                ctx.run.id,
                EventKind.LOG,
                {
                    "level": "info",
                    "message": "tracked files in build folders kept in the commit",
                    "files": sorted(tracked)[:LISTED_FILES],
                    "count": len(tracked),
                },
            )
        if junk:
            unstage(path, main_sha, junk)
            ctx.run_log.append_event(
                ctx.run.id,
                EventKind.LOG,
                {
                    "message": "build files left out of the commit",
                    "files": junk[:LISTED_FILES],
                    "count": len(junk),
                },
            )
            listed = ", ".join(junk[:5]) + (f" and {len(junk) - 5} more" if len(junk) > 5 else "")
            ctx.phase("integrate", f"{tid} · integrate · left out build files: {listed}")
        if refused := refused_change(path, main_sha, kept):
            self._abandon(ctx, journal, restore=True)
            if branch_sha(project.repo_path, branch) != main_sha:
                return None  # what looks like the ticket's may be main's: merged in just now
            return _result(IntegrationStatus.FAILED, refused)
        # The policy sees exactly what would land, less the notes SpoolHQ writes.
        ctx.step("policy", "running")
        mode = decide(ctx, main_sha)
        ctx.step("policy", "passed")
        if mode == "approval":
            self._abandon(ctx, journal, restore=True)
            policy = ctx.run.policy or {}
            reason = approval_message(ctx, describe(policy.get("rules", [])))
            return _result(IntegrationStatus.HELD, f"{tid} {reason}")
        ctx.step("integrate", "running")
        if problem := self._write_notes(ctx, main_sha):
            self._abandon(ctx, journal, restore=True)
            return _result(IntegrationStatus.FAILED, problem)
        land_resolutions(ctx)  # each its own commit, under the squash of the agent's work
        note, title = ctx.run.progress_note, ctx.ticket.meta.title
        sha = commit_staged(path, commit_message(tid, title, note, ctx.run.id))
        journal = self._state(ctx, journal, IntegrationState.COMMITTED, sha)
        return self._deliver(ctx, journal, sha, main_sha, mode)

    def _prepare(self, ctx: RunContext) -> IntegrationResult | None:
        """Before the merge, with the main checkout ready; a result stops the integration.
        Nothing to do locally; GitHub delivery fetches first here."""
        return None

    def _deliver(
        self, ctx: RunContext, journal: Integration, sha: str, main_sha: str, mode: DeliveryMode
    ) -> IntegrationResult | None:
        """Land the squash commit ``sha`` (``mode`` is ``direct`` without a remote):
        fast-forward main, tag, finish. None when main moved since ``main_sha`` (the
        integration starts over)."""
        project, tid = ctx.project, ctx.ticket_id
        repo, branch = project.repo_path, project.default_branch
        try:
            moved = not advance(repo, branch, sha, main_sha)
        except RepoNotReadyError as exc:
            self._abandon(ctx, journal, restore=True)
            return _result(IntegrationStatus.HELD, waiting_message(project, tid, exc))
        if moved:
            self._abandon(ctx, journal, restore=True)
            return None
        journal = self._state(ctx, journal, IntegrationState.ADVANCED)
        return self._finish(ctx, journal, sha)

    def _finish(self, ctx: RunContext, journal: Integration, sha: str) -> IntegrationResult:
        """Tag (and push the tags ``git.remote`` lacks), then ``finish``."""
        tid = ctx.ticket_id
        create_tag(ctx.project.repo_path, tag_name(tid), sha)
        publish_tags(ctx.project)
        journal = self._state(ctx, journal, IntegrationState.TAGGED)
        finish(
            ctx.run_log,
            ctx.worktrees,
            ctx.project,
            ctx.projects_dir,
            journal,
            ctx.worktree.branch,
        )
        ctx.run = ctx.run_log.get_run(ctx.run.id)
        return _result(IntegrationStatus.MERGED, f"{sha[:7]} · {tag_name(tid)}")

    def _write_notes(self, ctx: RunContext, main_sha: str) -> str | None:
        """Write the run note into the notes files in the worktree, where main's commit says
        they live, stage them and check them (``services/notes``): why the ticket is
        blocked, or None."""
        path, run = ctx.worktree.path, ctx.run
        decisions = tuple(Decision(**item) for item in run.decisions or [])
        note = RunNote(
            run.progress_note or NO_PROGRESS, run.progress_summary or NO_PROGRESS, decisions
        )
        merged_on = self.clock().astimezone(UTC).date()
        home = notes_home(CommitFiles(path, main_sha))
        approved = ctx.run_log.list_attempts(run.id)[-1]
        problems = stored_problems(read_artifact(ctx, approved, ArtifactName.REVIEW)) or []
        replaced = [p.replaces_decision for p in problems if p.replaces_decision is not None]
        title = ctx.ticket.meta.title
        try:
            files = mark_superseded(path, home, replaced, ctx.ticket_id, title)
            files += write_notes(path, ctx.ticket_id, title, note, merged_on, home)
        except NotesError as exc:
            return f"The notes files don't match: {exc}"
        for file in files:
            stage(path, file)
        broken = notes_problems(path, home)
        return f"The notes files don't match: {broken[0]}" if broken else None


# --- recovery -------------------------------------------------------------------------


def _branch_of(manager: WorktreeManager, journal: Integration) -> str | None:
    """The run's branch, from its SpoolHQ marker (a detached worktree doesn't name it)."""
    for branch, run_id in manager.markers().items():
        if run_id == str(journal.run_id) and branch.startswith(f"feat/{journal.ticket_id}-"):
            return branch
    return None


def recover_integrations(
    run_log: RunLog, project: Project, projects_dir: Path, worktrees_dir: Path
) -> list[str]:
    """Finish or undo the integrations a stopped daemon left open; one line per action.

    main at (or past) the squash commit: the advance happened, so tag, ticket ``done``
    and teardown are finished. main still at ``main_sha``: the worktree is put back on
    its branch and the ticket waits in ``awaiting_approval``. A main checkout with a
    rebase or merge in progress is never touched: it is reported and skipped.
    """
    repo, branch = project.repo_path, project.default_branch
    manager = WorktreeManager(repo, project.name, branch, worktrees_dir)
    actions: list[str] = []
    for journal in open_integrations(run_log):
        tid = journal.ticket_id
        operation = operation_in_progress(repo)
        if operation is not None:
            logger.error(
                "a %s is in progress in the main checkout; integration recovery skipped",
                operation,
                extra={"project": project.name, "ticket_id": tid},
            )
            actions.append(f"{tid}: skipped, a {operation} is in progress in {repo}")
            continue
        run_branch = _branch_of(manager, journal)
        sha = journal.commit_sha
        remote = project.git.remote
        if remote is not None and sha is not None:
            try:
                pushed = is_ancestor(repo, sha, fetch(repo, remote, branch))
            except GitError as exc:
                logger.error(
                    "cannot fetch; integration recovery skipped",
                    extra={"project": project.name, "ticket_id": tid, "error": str(exc)},
                )
                actions.append(f"{tid}: skipped, cannot fetch {remote}: {exc}")
                continue
            if pushed:
                try:
                    advance(repo, branch, sha, journal.main_sha)
                except RepoNotReadyError:
                    pass  # main catches up at the next integration's fetch
                create_tag(repo, tag_name(tid), sha)
                publish_tags(project)
                finish(run_log, manager, project, projects_dir, journal, run_branch)
                actions.append(f"{tid}: finished, pushed as {sha[:7]}")
                continue
        main = branch_sha(repo, branch)
        if sha is not None and main is not None and is_ancestor(repo, sha, main):
            finish(run_log, manager, project, projects_dir, journal, run_branch)
            actions.append(f"{tid}: finished, merged as {sha[:7]}")
            continue
        try:
            ensure_main_ready(repo, branch)
            reason = f"integration interrupted; {_hint(project.name, tid)}"
        except RepoNotReadyError:
            # A fast-forward cut off mid-checkout looks like this: leave it to a person.
            reason = (
                f"integration interrupted while updating {repo}; "
                "check git status there before retrying"
            )
        path = manager.path_for(tid)
        status = RunStatus.AWAITING_APPROVAL
        if run_branch is not None and path.is_dir():
            if unsafe := check_worktree(run_log, journal.run_id, repo, path):
                status, reason = RunStatus.BLOCKED, unsafe
            else:
                restore_branch(path, run_branch)
        set_status(project.name, tid, status.value, projects_dir=projects_dir)
        _set_run(run_log, journal.run_id, status, reason)
        set_integration_state(run_log, journal.id, IntegrationState.ABANDONED)
        actions.append(f"{tid}: {reason}")
    return actions
