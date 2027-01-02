"""The automatic block resolver (T95): in an unattended project that allows it, an agent
may change a blocked ticket's own criteria, within limits this module enforces, or send
unfinished work back with a note (T129).

``drive_ticket`` is ``drive`` with that step after a block. The agent sees the ticket, the
block and the change, in an empty folder, so nothing else (the implementer's run note least
of all) can reach it. Its answer is untrusted: ``resolver_answer`` turns it into a proposed
case file and checks what was produced against the allowlist. The ticket file is outside
git and is never written: a changed item's new text is kept in the ticket's case file, next
to its assertions, and laid over the ticket wherever it is judged (``as_judged``). So one
commit holds a whole resolution and reverting it undoes the whole of it. See
``docs/run-loop.md#the-block-resolver``.
"""

import dataclasses
import json
import logging
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from spoolhq.services.agents import AgentEvent, AgentPolicy, Budget, Outcome
from spoolhq.services.context import (
    escape_closing_tag,
    product_vars,
    render_template,
    spec_block,
)
from spoolhq.services.gates import CaseError, CaseFile, case_path, parse_case_file
from spoolhq.services.git import CommitFiles, merge_head, run_git
from spoolhq.services.planner.criteria import interface_commands
from spoolhq.services.projects import Project, ProjectError, load_project, plan_in, spec_text
from spoolhq.services.review import trim_diff
from spoolhq.services.runloop.artifacts import item_result
from spoolhq.services.runloop.gitlink import broken_link
from spoolhq.services.runloop.guards import edited_cases, merge_base, off_limits, reviewed_change
from spoolhq.services.runloop.lock_commits import head, restore, spoolhq_commit, uncommitted
from spoolhq.services.runloop.machine import drive, next_kind
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.product import Rejection, rejections, sent_back
from spoolhq.services.runloop.resolutions import (
    NOTE,
    SENT_BACK,
    Change,
    Resolution,
    can_send_back,
    listed,
    note_for,
    resolutions_since_person,
    resolver_commits,
    run_resolutions,
    said,
    ticket_resolutions,
)
from spoolhq.services.runloop.resolver_answer import (
    Answer,
    Proposal,
    RefusedResolution,
    apply_resolved,
    ignored,
    outside_allowlist,
    parse_answer,
    propose,
)
from spoolhq.services.runloop.retries import over_budget, record_unblock
from spoolhq.services.runs import (
    UNBLOCKED_BY_USER,
    ArtifactName,
    Attempt,
    AttemptKind,
    EventKind,
    RunLog,
    append_transcript,
    attempt_files,
)
from spoolhq.services.tickets import Ticket, brief_text, load_ticket

logger = logging.getLogger(__name__)

RESOLVER_TEMPLATE = "resolver.md.j2"
RESOLVER_AUTHOR = "SpoolHQ resolver <spoolhq@localhost>"
MAX_REJECTIONS = 10
BUDGET = Budget(max_turns=5, max_usd=None, max_tokens=None, timeout_s=600)


# --- the ticket as it is judged -------------------------------------------------------


def _cases_at(path: Path, ref: str, file: str, ticket_id: str) -> tuple[str | None, CaseFile]:
    """The case file's text at ``ref`` (None without one) and its content; CaseError."""
    shown = run_git(["show", f"{ref}:{file}"], path)
    if shown.returncode != 0:
        return None, CaseFile(ticket=ticket_id, cases=[])
    return shown.stdout, parse_case_file(shown.stdout, ticket_id)


def as_judged(
    ticket: Ticket,
    settings: Project,
    repo: Path,
    run_log: RunLog | None = None,
    run_id: int | None = None,
) -> Ticket:
    """``ticket`` with the text the resolver gave its items, for the run loop and for
    ``spool review``. Read from the run's last resolver commit, or the default branch when it
    has none or git no longer holds it: never from the worktree, which the agent can write."""
    commits = resolver_commits(run_log, run_id) if run_log and run_id is not None else []
    file = case_path(settings.gates.acceptance_dir, ticket.id)
    refs = (*commits[-1:], settings.default_branch)
    try:
        shown = (_cases_at(repo, ref, file, ticket.id) for ref in refs)
        resolved = next((cases.resolved for text, cases in shown if text is not None), [])
    except CaseError:
        return ticket
    if not resolved:
        return ticket
    return dataclasses.replace(ticket, body=apply_resolved(ticket.text, resolved))


# --- when -----------------------------------------------------------------------------


def _allowed(ctx: RunContext) -> tuple[Project, Attempt] | None:
    """The project's settings and the failed attempt, when the project lets the resolver act
    on such a block at all."""
    try:  # read again: a permission taken back during a long run counts at once
        settings = load_project(ctx.project.name, projects_dir=ctx.projects_dir)
    except ProjectError:
        return None
    if settings.plan == "repository":  # shared, so what the run started with counts
        settings = settings.model_copy(update={"limits": ctx.project.limits})
    if not (settings.run.unattended and settings.run.resolve_blocks):
        return None
    attempts = ctx.run_log.list_attempts(ctx.run.id)
    if not attempts or attempts[-1].failure is None:
        return None  # blocked on something no attempt failed on, so there is no fingerprint
    return settings, attempts[-1]


def _acted(ctx: RunContext) -> list[Resolution]:
    """Each time it acted on the ticket; one that gave no answer did not act."""
    return [r for r in ticket_resolutions(ctx.run_log, ctx.ticket_id) if r.status != "failed"]


def _used_up(ctx: RunContext) -> str | None:
    """That the resolver, though allowed, has no turn left; None when it never had one."""
    allowed, acted = _allowed(ctx), len(_acted(ctx))
    if allowed is None or not acted or acted < (most := allowed[0].limits.max_resolutions):
        return None
    return (
        f"SpoolHQ's resolver wasn't asked: it already acted {acted} of {most} times on this ticket"
    )


def _blocked_attempt(ctx: RunContext) -> Attempt | None:
    """The attempt whose failure the resolver may look at, or None: a person's then."""
    allowed = _allowed(ctx)
    if allowed is None:
        return None
    settings, attempt = allowed
    acted = _acted(ctx)
    if len(acted) >= settings.limits.max_resolutions:
        return None
    failure = attempt.failure or {}
    same = (failure["fingerprint"], failure.get("detail"))
    if any((r.fingerprint, r.detail) == same for r in acted):
        if not _only_problems_open(ctx, attempt):  # their files don't tell two apart
            return None
    if over_budget(ctx) or (ctx.ceiling is not None and ctx.ceiling()):
        return None
    if uncommitted(ctx) or merge_head(ctx.worktree.path):
        return None
    if edited_cases(ctx):
        return None  # its commit would make the agent's own edit of the cases look like SpoolHQ's
    return attempt


def drive_ticket(ctx: RunContext, kind: AttemptKind | None) -> Ending:
    """``drive``, and after a block the resolver when it may act: what it changes gets a
    fresh round, as a person's unblock does. What it tried since a person last acted is in the
    final block's reason, or that it had no turn left for this block."""
    while True:
        ending = drive(ctx, kind)
        if ending.kind is not EndKind.BLOCKED or broken_link(ctx):
            return ending
        used_up = _used_up(ctx)  # before it is asked: its answer can take the last turn
        if resolve(ctx, ending.reason or "blocked"):
            kind = AttemptKind.PR_CHANGES
            continue
        if ctx.flags.cancel.is_set() and not ctx.flags.stop.is_set():
            return Ending(EndKind.CANCELLED)
        did = [said(r) for r in resolutions_since_person(ctx.run_log, ctx.run.id)]
        parts = [ending.reason or "blocked", *did, *([used_up] if used_up else [])]
        return dataclasses.replace(ending, reason=_joined(parts))


def _joined(parts: list[str]) -> str:
    """Sentences in one text; one that already ends with a full stop gets no second."""
    return ". ".join([*(part.rstrip().removesuffix(".") for part in parts[:-1]), parts[-1]])


def resume_kind(run_log: RunLog, run_id: int) -> AttemptKind | None:
    """``next_kind``, except that a run stopped between a resolution, or an unblock, and its
    attempt goes on with that attempt."""
    attempts, found = run_log.list_attempts(run_id), run_resolutions(run_log, run_id)
    if attempts and found and found[-1].status == "applied":
        if found[-1].attempt == attempts[-1].number:
            return AttemptKind.PR_CHANGES
    if attempts and _unblocked_since(run_log, run_id, attempts[-1]):
        return AttemptKind.PR_CHANGES
    return next_kind(attempts)


def _unblocked_since(run_log: RunLog, run_id: int, last: Attempt) -> bool:
    """Whether the user unblocked the ticket after ``last``: the next attempt has the note."""
    for event in reversed(run_log.events_since(0, run_id=run_id, limit=100_000)):
        if event.attempt_id == last.id:
            return False
        if event.payload.get("message") == UNBLOCKED_BY_USER:
            return True
    return False


# --- what it sees ---------------------------------------------------------------------


def _artifact(ctx: RunContext, attempt: Attempt, name: ArtifactName) -> dict[str, Any]:
    path = attempt_files(ctx.workspace, attempt).get(name.value)
    data = json.loads(path.read_text(encoding="utf-8")) if path is not None else {}
    return data if isinstance(data, dict) else {}


def _only_problems_open(ctx: RunContext, attempt: Attempt) -> list[Rejection]:
    """The ticket's newest rejections, oldest first, when product problems and scope findings
    are all that is open; else none. A review only runs once every gate passed, so a rejected
    attempt with every item met has nothing else. None either for a ticket no review ever
    sent back for a product problem."""
    found = rejections(ctx.run_log, ctx.ticket_id)
    if not found or found[0].attempt.id != attempt.id or found[0].unmet:
        return []
    if not any(rejection.problems for rejection in found):
        return []
    return found[:MAX_REJECTIONS][::-1]


def resolver_prompt(
    ctx: RunContext, attempt: Attempt, block: str, file: str | None, cases: CaseFile
) -> str:
    """The artifacts and the change, each escaped for its own block. Nothing the implementer
    said about its work is among them."""
    reviewed = _artifact(ctx, attempt, ArtifactName.REVIEW)
    failures = _artifact(ctx, attempt, ArtifactName.GATES).get("failures", [])
    asserted = {entry.item: entry.assertions for entry in cases.items}
    words = f"{ctx.ticket.meta.title}\n{ctx.ticket.text}"

    def esc(value: object, tag: str) -> str:
        return escape_closing_tag(str(value), tag)

    variables: dict[str, Any] = {
        "ticket": {
            "id": ctx.ticket_id,
            "title": esc(ctx.ticket.meta.title, "ticket"),
            "body": esc(ctx.ticket.text, "ticket"),
        },
        "items": [
            {
                "index": index,
                "text": esc(item.text, "done_when"),
                "assertions": [esc(one, "done_when") for one in asserted.get(index, [])],
            }
            for index, item in enumerate(ctx.ticket.done_when, start=1)
        ],
        "spec": spec_block(spec_text(ctx.project.name, projects_dir=ctx.projects_dir), words),
        "feature": spec_block(
            brief_text(plan_in(ctx.workspace), ctx.ticket.meta.feature), words, "feature"
        ),
        "cases": esc(file, "cases") if file else None,
        "block": esc(block, "block"),
        "gates": [
            {"command": esc(f["command"], "gates"), "output": esc(f["output_excerpt"], "gates")}
            for f in failures
        ],
        "review": [
            {
                "index": int(item["index"]),
                "result": item_result(item),
                "reason": esc(
                    item["reason"] + (f" ({item['downgraded']})" if item.get("downgraded") else ""),
                    "review",
                ),
            }
            for item in reviewed.get("items", [])
        ],
        "scope_findings": [
            {"file": esc(f["file"], "review"), "reason": esc(f["reason"], "review")}
            for f in reviewed.get("scope_findings", [])
        ],
        "product_problems": product_vars(sent_back(reviewed), "review"),
        "send_back": can_send_back(attempt),
        "off_limits": off_limits(
            CommitFiles(ctx.worktree.path, merge_base(ctx)), ctx.project, ctx.notes_home
        ),
        "rejections": [
            {
                "attempt": found.attempt.number,
                "unmet": found.unmet,
                "problems": product_vars(found.problems, "rejections"),
                "scope": [
                    {"file": esc(file, "rejections"), "reason": esc(reason, "rejections")}
                    for file, reason in found.scope
                ],
            }
            for found in _only_problems_open(ctx, attempt)
        ],
        "diff": esc(
            trim_diff(reviewed_change(ctx, notes=False)[0], ctx.project.gates.test_paths)[0], "diff"
        ),
    }
    prompts = ctx.workspace / "prompts"
    return render_template(RESOLVER_TEMPLATE, variables, override_dir=prompts)[0]


class _NoAnswer(Exception):
    """The agent's run didn't complete."""


@contextmanager
def empty_repository(home: Path) -> Iterator[Path]:
    """A new, empty repository for the agent, removed after. Under the SpoolHQ home, never the
    system temp folder: Codex refuses one there, since its sandbox can write all of it."""
    scratch = home / "resolver"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp).resolve()
        run_git(["init", "--quiet"], folder).check()  # Codex runs only in a repository
        yield folder


def _ask(ctx: RunContext, attempt: Attempt, prompt: str) -> Answer:
    """One fresh, read-only run on the planner's backend, in an empty repository."""
    runner = ctx.agents.planner or ctx.agents.implementer
    final: list[str] = []

    def on_raw(message: dict[str, Any]) -> None:
        if message.get("type") == "result" and isinstance(message.get("result"), str):
            final.append(message["result"])
        append_transcript(attempt, message)

    def ignore(_event: AgentEvent) -> None:
        pass

    with empty_repository(ctx.home) as folder:
        result = runner.run(
            prompt,
            AgentPolicy.read_only_for(folder, ctx.home, role="planner"),
            BUDGET,
            on_event=ignore,
            on_raw=on_raw,
            cancel=ctx.flags.cancel,
        )
    ctx.run_log.record_usage(
        attempt.id,
        result.input_tokens,
        result.output_tokens,
        result.cost_micro_usd,
        result.cache_read_tokens,
    )
    if result.outcome is not Outcome.COMPLETED:
        raise _NoAnswer(f"its run ended: {result.outcome.value} {result.error or ''}".strip())
    return parse_answer(final[-1] if final else result.summary)


# --- acting ---------------------------------------------------------------------------


def resolve(ctx: RunContext, block: str) -> bool:
    """Let the resolver act on a blocked ticket, if it may. True when it changed something;
    whatever it did is one ``resolution`` event, and a refusal leaves the branch as it was."""
    attempt = _blocked_attempt(ctx)
    if attempt is None:
        return False
    tid, start = ctx.ticket_id, head(ctx)
    ctx.phase("resolver", f"{tid} · blocked · {block}", attempt)
    ctx.phase("resolver", f"{tid} · resolver · asking whether the ticket is at fault", attempt)
    record: dict[str, Any] = {
        "attempt": attempt.number,
        "fingerprint": (attempt.failure or {})["fingerprint"],
        "detail": (attempt.failure or {}).get("detail"),
        "block": block,
        "status": "failed",
        "reason": "",
        "changes": [],
        "commit": None,
        "ignored": [],
    }
    try:
        _act(ctx, attempt, block, record)
    except Exception as exc:
        refused = isinstance(exc, RefusedResolution)
        if not refused and not isinstance(exc, _NoAnswer):
            logger.exception("the resolver failed", extra={"run_id": ctx.run.id})
        record |= {"status": "refused" if refused else "failed", "reason": str(exc)}
        record |= {"changes": [], "commit": None}
        run_git(["reset", "--quiet", "--soft", start], ctx.worktree.path).check()
        restore(ctx, start, uncommitted(ctx))
    ctx.run_log.append_event(ctx.run.id, EventKind.RESOLUTION, record, attempt_id=attempt.id)
    done = run_resolutions(ctx.run_log, ctx.run.id)[-1]
    ctx.phase("resolver", f"{tid} · resolver · {done.summary}", attempt)
    if done.status != "applied":
        return False
    together = bool(_only_problems_open(ctx, attempt))
    note = {"resolver_note": note_for(done.changes, together=together)}
    record_unblock(ctx.run_log, ctx.run.id, "unblocked by SpoolHQ's resolver", note, reset=True)
    ctx.ticket = as_judged(
        _ticket(ctx), ctx.project, ctx.project.repo_path, ctx.run_log, ctx.run.id
    )
    return True


def _ticket(ctx: RunContext) -> Ticket:
    return load_ticket(ctx.project.name, ctx.ticket_id, projects_dir=ctx.projects_dir)


def _act(ctx: RunContext, attempt: Attempt, block: str, record: dict[str, Any]) -> None:
    """Ask, check, and commit; ``record`` gets what happened."""
    path = case_path(ctx.project.gates.acceptance_dir, ctx.ticket_id)
    file, cases = _cases_at(ctx.worktree.path, "HEAD", path, ctx.ticket_id)
    answer = _ask(ctx, attempt, resolver_prompt(ctx, attempt, block, file, cases))
    record |= {"ignored": ignored(answer), "reason": answer.reason}
    if answer.action == "decline":
        record["status"] = "declined"
        return
    if answer.action == "send_back" and not can_send_back(attempt):
        raise RefusedResolution("only work that failed a gate or a review can be sent back")
    if answer.action in ("note", "send_back"):
        what = SENT_BACK if answer.action == "send_back" else NOTE
        changes: tuple[Change, ...] = (Change(what, None, answer.note),)
    else:
        original = _ticket(ctx).text
        proposal = propose(
            answer,
            ctx.ticket_id,
            apply_resolved(original, cases.resolved),
            file,
            commands=list(ctx.project.commands.for_implementer().values()),
            exact=interface_commands(ctx.ticket).exact,
        )
        changes = proposal.changes
        record["commit"] = _commit(ctx, attempt, path, original, cases, proposal, answer.reason)
    record |= {"status": "applied", "changes": [dataclasses.asdict(c) for c in changes]}


def _commit(
    ctx: RunContext,
    attempt: Attempt,
    path: str,
    original: str,
    cases: CaseFile,
    proposal: Proposal,
    reason: str,
) -> str:
    """Write the case file, check what that really changed against the allowlist, and commit
    it alone, authored by the resolver."""
    root = ctx.worktree.path.resolve()
    target = root / path
    if target.is_symlink() or not target.parent.resolve().is_relative_to(root):
        raise RefusedResolution(f"{path} leads outside the repository")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(proposal.text.encode("utf-8"))
    produced = parse_case_file(target.read_bytes().decode("utf-8"), ctx.ticket_id)
    texts = [apply_resolved(original, file.resolved) for file in (cases, produced)]
    if bad := outside_allowlist(
        uncommitted(ctx), path, (texts[0], texts[1]), (cases, produced), proposal.touched
    ):
        raise RefusedResolution(f"it touches what it may not: {', '.join(bad)}")
    body = f"Why: {reason}\n\n{listed(proposal.changes)}"
    subject = "acceptance criteria changed"
    sha = spoolhq_commit(ctx, attempt, [path], subject, author=RESOLVER_AUTHOR, body=body)
    if sha is None:
        raise RefusedResolution("it changes nothing")
    return sha


def land_resolutions(ctx: RunContext) -> None:
    """During the squash (HEAD on main, the ticket's tree staged): commit each resolution
    again by itself, message and author kept, so the agent's squash on top holds none of it."""
    path = case_path(ctx.project.gates.acceptance_dir, ctx.ticket_id)
    commits = resolver_commits(ctx.run_log, ctx.run.id)
    tree = ctx.worktree.path
    for sha in commits:
        run_git(["checkout", "--quiet", sha, "--", path], tree).check()
        if run_git(["diff", "--quiet", "HEAD", "--", path], tree).returncode == 0:
            continue
        identity = ["-c", "user.useConfigOnly=true"]
        only = ["commit", "--quiet", "--no-verify", "-C", sha, "--only", "--", path]
        run_git([*identity, *only], tree).check()
    if commits:  # what main brought into the file meanwhile, if anything, stays staged
        run_git(["checkout", "--quiet", ctx.worktree.branch, "--", path], tree).check()
