"""Checks on what an attempt may touch: agent settings (blocked, a security issue), the
plan in ``.spoolhq/``, and the notes files, acceptance cases and UI spec only SpoolHQ writes
(sent back to the agent), what no merge may bring (``refused_change``), and
the ticket's changes the built-in gates check. All look at the whole branch against a merge
base, so main moving meanwhile never counts.
"""

from collections.abc import Sequence
from pathlib import Path

from spoolhq.services.agents import changed_settings, repo_settings_refusal
from spoolhq.services.gates import FileChange, case_path
from spoolhq.services.git import (
    CommitFiles,
    changed_paths,
    is_secret,
    outside_symlinks,
    run_git,
    too_large,
)
from spoolhq.services.notes import NotesHome, is_notes_path
from spoolhq.services.projects import PLAN_DIR, Project, plan_files
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.resolutions import resolver_commits
from spoolhq.services.runs import Attempt, AttemptStatus
from spoolhq.services.uispec import SCREENS_DIR, SPEC_FILE, is_ours

# Agent settings at any depth (repo_settings.is_settings_path), so git never lists
# big ignored trees such as node_modules.
SETTINGS_PATHSPECS = (":(glob)**/.claude/**", ":(glob)**/.codex/**", ":(glob)**/.mcp.json")


def _git(ctx: RunContext, *args: str) -> str:
    return run_git(args, ctx.worktree.path).check().stdout


def refused_settings(ctx: RunContext, attempt: Attempt) -> Ending | None:
    """Blocked before any agent starts if a backend of this run would load the repo's
    own agent settings (checked every attempt: an earlier one could have left some)."""
    for runner in (ctx.agents.implementer, ctx.agents.reviewer):
        if refused := repo_settings_refusal(runner, ctx.worktree.path):
            ctx.step("implement", "failed", attempt)
            ctx.run_log.finish_attempt(attempt.id, AttemptStatus.ERROR)
            return Ending(EndKind.BLOCKED, refused)
    return None


def planted_settings(ctx: RunContext, attempt: Attempt) -> Ending | None:
    """Blocked if the branch adds or changes agent settings, committed or git-ignored, so
    they never reach main or the next attempt."""
    committed = _git(ctx, "diff", "--name-only", "-z", f"{ctx.worktree.base_sha}...HEAD")
    ignored = _git(
        ctx,
        "ls-files",
        "-z",
        "--others",
        "--ignored",
        "--exclude-standard",
        "--",
        *SETTINGS_PATHSPECS,
    )
    files = changed_settings([*committed.split("\0"), *ignored.split("\0")])
    if not files:
        return None
    ctx.step("policy", "failed", attempt)
    ctx.run_log.finish_attempt(attempt.id, AttemptStatus.ERROR)
    return Ending(EndKind.BLOCKED, f"The agent changed agent settings: {', '.join(files)}")


def attempt_message(ticket_id: str, number: int) -> str:
    """The subject of an attempt's commit: the agent's work, unlike SpoolHQ's own commits."""
    return f"spool: {ticket_id} attempt {number}"


def _notes_reference(ctx: RunContext) -> str:
    """The newest commit on the branch that no attempt made (the squash pushed to a pull
    request, a merge of main), else the branch's base: the notes files are SpoolHQ's there."""
    prefix = attempt_message(ctx.ticket_id, 0)[:-1]
    log = _git(ctx, "log", "--first-parent", "--format=%H %s", f"{ctx.worktree.base_sha}..HEAD")
    for line in log.splitlines():
        sha, _, subject = line.partition(" ")
        if not subject.startswith(prefix):
            return sha
    return ctx.worktree.base_sha


def edited_notes(ctx: RunContext) -> list[str]:
    """The notes files the attempts add, change or delete (renames count both ways), since
    the merge base with the reference, so main or SpoolHQ changing them never counts."""
    since = f"{_notes_reference(ctx)}...HEAD"
    changed = _git(ctx, "diff", "--name-only", "--no-renames", "-z", since).split("\0")
    home = ctx.notes_home
    return sorted(path for path in changed if is_notes_path(path, home))


def resolved_case_file(ctx: RunContext) -> str | None:
    """The ticket's case file, while it is exactly what the block resolver last committed on
    this branch (T95): SpoolHQ's change, neither the agent's edit nor work to review."""
    commits = resolver_commits(ctx.run_log, ctx.run.id)
    if not commits:
        return None
    path = case_path(ctx.project.gates.acceptance_dir, ctx.ticket_id)
    refs = [f"{commit}:{path}" for commit in (commits[-1], "HEAD")]
    blobs = [run_git(("rev-parse", "--verify", "-q", ref), ctx.worktree.path) for ref in refs]
    same = all(b.returncode == 0 for b in blobs) and blobs[0].stdout == blobs[1].stdout
    return path if same else None


def reviewed_change(ctx: RunContext, *, notes: bool = True) -> tuple[str, tuple[str, ...]]:
    """The ticket's diff and the files in it, less the block resolver's own change; without
    ``notes``, less the notes files too, which hold the agent's run note once written."""
    # Not the worktree's base: after a merge of main, main's changes aren't the ticket's.
    change, own = f"{merge_base(ctx)}...HEAD", resolved_case_file(ctx)
    files, home = changed_paths(ctx.worktree.path, change), ctx.notes_home
    out = [path for path in files if path == own or (not notes and is_notes_path(path, home))]
    diff = _git(ctx, "diff", change, "--", ".", *(f":(exclude,literal){path}" for path in out))
    return diff, tuple(path for path in files if path not in out)


def edited_cases(ctx: RunContext) -> list[str]:
    """Every file under ``gates.acceptance_dir`` the branch adds, changes or deletes since
    the merge base with the default branch. Any change counts: loosening a case is the
    YAML form of a skip marker. SpoolHQ commits the cases to main before the branch; what
    its block resolver committed on the branch isn't the agent's."""
    folder = ctx.project.gates.acceptance_dir.strip("/")
    since = f"{merge_base(ctx)}...HEAD"
    changed = _git(ctx, "diff", "--name-only", "--no-renames", "-z", since, "--", folder)
    own = resolved_case_file(ctx)
    return sorted(path for path in changed.split("\0") if path and path != own)


def off_limits(files: CommitFiles, project: Project, home: NotesHome) -> tuple[str, ...]:
    """What the ``edited_…`` functions refuse, for the agents
    that say what to fix (T126); ``files`` is the commit the change starts from."""
    notes = (home.progress, home.decisions, f"{home.progress_dir}/", f"{home.decisions_dir}/")
    ui = (SPEC_FILE, f"{SCREENS_DIR}/") if is_ours(files.read(SPEC_FILE) or "") else ()
    return (*notes, *ui, f"{project.gates.acceptance_dir.strip('/')}/", f"{PLAN_DIR}/")


def edited_plan(ctx: RunContext) -> list[str]:
    """The files of the plan in ``.spoolhq/`` that the branch adds, changes, deletes or moves,
    measured like ``edited_cases``. It holds in every project, wherever its plan is: with the
    plan on the machine, such files would wait there for the day it moves."""
    since = f"{merge_base(ctx)}...HEAD"
    return plan_files(_git(ctx, "diff", "--name-only", "--no-renames", "-z", since).split("\0"))


def refused_change(worktree: Path, main_sha: str, files: Sequence[str]) -> str | None:
    """Why the staged squash on ``main_sha``, which changes ``files``, can't be merged. The
    last look: what a formatter, a lock command, the resolver or a solved conflict brought in
    after the attempt's own checks is in it too."""
    if plan := plan_files(files):
        return f"refusing to merge a change to the plan: {', '.join(plan)}"
    if secrets := [path for path in files if is_secret(path)]:
        return f"refusing to commit likely secrets: {', '.join(secrets)}"
    if links := outside_symlinks(worktree, main_sha):
        link, target = links[0]
        return f"refusing to commit a symlink that points outside the repo: {link} -> {target}"
    if big := too_large(worktree, files):
        return f"file too large to commit: {big[0]} ({big[1] / 2**20:.1f} MB)"
    return None


def edited_ui_spec(ctx: RunContext) -> list[str]:
    """The committed UI spec's files that the branch adds, changes or deletes, measured like
    ``edited_cases``; empty when the spec there isn't SpoolHQ's."""
    base = merge_base(ctx)
    if not is_ours(CommitFiles(ctx.worktree.path, base).read(SPEC_FILE) or ""):
        return []
    args = ("diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD")
    changed = _git(ctx, *args, "--", SPEC_FILE, SCREENS_DIR)
    return sorted(path for path in changed.split("\0") if path)


def protected_edit(ctx: RunContext) -> str | None:
    """Why the attempt goes back to the agent for touching what only SpoolHQ or the user
    writes (the plan, notes files, acceptance cases, the approved UI spec), or ``None``."""
    if files := edited_plan(ctx):
        return f"The agent changed the plan: {', '.join(files)}; put them back"
    if files := edited_notes(ctx):
        edited = f"The agent edited notes files: {', '.join(files)}"
        return f"{edited}; put progress and decisions in the run note instead"
    if files := edited_cases(ctx):
        return (
            f"The agent changed its acceptance cases: {', '.join(files)}; make them pass "
            "without editing anything under " + ctx.project.gates.acceptance_dir
        )
    if files := edited_ui_spec(ctx):
        return (
            f"The agent changed the approved UI spec: {', '.join(files)}; put them back and "
            "build what the spec says"
        )
    return None


def merge_base(ctx: RunContext) -> str:
    """Where the ticket's own changes start: main merged into the branch never counts."""
    base = run_git(("merge-base", ctx.project.default_branch, "HEAD"), ctx.worktree.path)
    return base.stdout.strip() if base.returncode == 0 else ctx.worktree.base_sha


def _added_lines(ctx: RunContext, since: str, *paths: str) -> tuple[tuple[int, str], ...]:
    """The lines the ticket adds to one file, numbered in the new file, from ``-U0``.
    Only lines inside hunks count, so an added line starting with ``++`` is still one."""
    diff = _git(
        ctx,
        "diff",
        "-U0",
        "-M",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        since,
        "HEAD",
        "--",
        *paths,
    )
    added: list[tuple[int, str]] = []
    number, in_hunk = 0, False
    for line in diff.split("\n"):
        if line.startswith("@@"):
            in_hunk = True
            number = int(line.split("+", 1)[1].split(",", 1)[0].split(" ", 1)[0])
        elif in_hunk and line.startswith("+"):
            added.append((number, line[1:]))
            number += 1
    return tuple(added)


def ticket_changes(ctx: RunContext, *, with_added: bool = True) -> list[FileChange]:
    """The files the ticket adds, changes, renames or deletes, each with its content
    before the ticket and its added lines, for the built-in gates. "Before" is the merge
    base with the default branch, so main merged into the branch never counts."""
    since = merge_base(ctx)
    status = _git(ctx, "diff", "--name-status", "-M", "--diff-filter=AMRD", "-z", since, "HEAD")
    fields = iter(status.split("\0"))
    found: list[FileChange] = []
    for kind in fields:
        if not kind:
            continue
        old = new = next(fields)
        renamed = kind.startswith("R")
        if renamed:
            new = next(fields)
        before = None
        if not kind.startswith("A"):
            shown = run_git(("show", f"{since}:{old}"), ctx.worktree.path)
            before = shown.stdout.encode("utf-8") if shown.returncode == 0 else None
        deleted = kind.startswith("D")
        paths = (old, new) if renamed else (new,)
        added = _added_lines(ctx, since, *paths) if with_added and not deleted else ()
        found.append(FileChange(new, before, deleted, old if renamed else None, added))
    return found


def changed_files(ctx: RunContext) -> list[tuple[str, bytes | None]]:
    """The files the ticket adds, changes or renames with their content before it, for
    the file-size gate."""
    return [
        (change.path, change.before)
        for change in ticket_changes(ctx, with_added=False)
        if not change.deleted
    ]
