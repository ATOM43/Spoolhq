"""Discarding a feature: its draft brief and all its draft tickets, edited ones too. Its UI draft
makes room for what was there before (``ui_before.py``).

Only files on this machine change: never an approved ticket, never a file in the repository. The
paths come from the listing of the plan's folders or are fixed names, and no link is followed.
"""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from spoolhq.core.ids import id_key
from spoolhq.services.planner.features import GONE
from spoolhq.services.planner.store import (
    PLAN_FILE,
    recorded_feature,
    recorded_hashes,
    source_hash,
)
from spoolhq.services.planner.ui_before import link_problem, put_back
from spoolhq.services.planner.ui_claims import UI_SPEC_FILE
from spoolhq.services.projects import Plan, plan_in
from spoolhq.services.scheduler import ticket_files_lock
from spoolhq.services.tickets import (
    Brief,
    FeatureState,
    Ticket,
    TicketError,
    brief_id,
    brief_path,
    briefs_of,
    draft_briefs,
    feature_state,
    list_tickets,
    project_run_data,
    replace_all,
    ticket_path,
    tickets_of,
    unknown_feature,
)

APPROVED = "{} is approved and can't be discarded"
CHANGED = "The drafts of {} changed. Look at them again"


@dataclass(frozen=True)
class Drafts:
    """What of a feature lies only on this machine."""

    briefs: tuple[str, ...]
    """The names of its draft files: none once it is approved, several when they share an id, and
    none when the file is gone."""
    committed: bool
    """The repository has a brief with its id."""
    tickets: tuple[str, ...]
    edited: tuple[str, ...]
    """Those of ``tickets`` that aren't as the planner wrote them, or of which nobody knows; then
    ``UI.md``, when the user changed the feature's."""
    paths: tuple[Path, ...]
    """Every file that goes with it."""
    writes: Mapping[Path, str]
    """The UI draft and its record as they were before the feature."""


@dataclass(frozen=True)
class FeatureDetail:
    """A feature with its drafts, also when its brief can't be read."""

    id: str
    brief: Brief | None
    """The repository's when that has one. None: no file with the id can be read."""
    errors: tuple[str, ...]
    """What is wrong with the files that have its id."""
    state: FeatureState
    approved: bool
    tickets: tuple[str, ...]
    drafts: Drafts


def _tickets_here(plan: Plan) -> list[Ticket]:
    """Every ticket file on this machine that can be read, whatever the repository has."""
    return tickets_of(Plan(plan.run_data)).tickets


def _ids(tickets: Collection[Ticket]) -> tuple[str, ...]:
    return tuple(sorted({ticket.id for ticket in tickets}, key=id_key))


def _is_draft_of(ticket: Ticket, feature_id: str) -> bool:
    return ticket.meta.feature == feature_id and ticket.meta.status == "draft"


def feature_drafts(project: str, feature_id: str, *, projects_dir: Path) -> Drafts:
    """TicketError for an unknown feature."""
    run_data = project_run_data(project, projects_dir=projects_dir)
    plan = plan_in(run_data)
    briefs, committed = draft_briefs(plan, feature_id)
    tickets = [ticket for ticket in _tickets_here(plan) if _is_draft_of(ticket, feature_id)]
    if not (briefs or committed or tickets):
        raise TicketError(unknown_feature(plan, feature_id))
    hashes = recorded_hashes(run_data)
    planned = recorded_feature(run_data)
    paths = [run_data / brief_path(name) for name in briefs]
    paths += [ticket_path(project, t.file_name, projects_dir=projects_dir) for t in tickets]
    paths += [run_data / PLAN_FILE] if planned and planned[0] == feature_id else []
    ui = put_back(run_data, feature_id)
    edited = _ids([t for t in tickets if hashes.get(t.id) != source_hash(t)])
    return Drafts(
        briefs=tuple(briefs),
        committed=committed,
        tickets=_ids(tickets),
        edited=(*edited, UI_SPEC_FILE) if ui.edited else edited,
        paths=(*paths, *ui.gone),
        writes=ui.writes,
    )


def feature_detail(project: str, feature_id: str, *, projects_dir: Path) -> FeatureDetail:
    """TicketError for an unknown feature; a brief that can't be read or is gone is in
    ``errors``."""
    drafts = feature_drafts(project, feature_id, projects_dir=projects_dir)
    found = briefs_of(plan_in(project_run_data(project, projects_dir=projects_dir)))
    listing = list_tickets(project, projects_dir=projects_dir)
    own = [ticket for ticket in listing.tickets if ticket.meta.feature == feature_id]
    state = feature_state(feature_id, own)
    bad = [file for file in found.invalid if brief_id(file.file_name) == feature_id]
    errors = [error for file in bad for error in file.errors]
    if not (drafts.briefs or drafts.committed):
        errors = [GONE.format(feature_id)]
    return FeatureDetail(
        id=feature_id,
        brief=next((brief for brief in found.briefs if brief.id == feature_id), None),
        errors=tuple(errors),
        state=state,
        approved=drafts.committed or state != "draft",
        tickets=tuple(sorted({*_ids(own), *drafts.tickets}, key=id_key)),
        drafts=drafts,
    )


def and_list(ids: Collection[str]) -> str:
    *first, last = ids
    return f"{', '.join(first)} and {last}" if first else last


def _check_needed(feature_id: str, kept: list[Ticket], gone: set[str]) -> None:
    """TicketError when a ticket that stays depends on one that goes."""
    needs = {t.id: sorted(gone & {*t.meta.depends_on}, key=id_key) for t in kept}
    needs = {ticket_id: on for ticket_id, on in needs.items() if on}
    if not needs:
        return
    each = "; ".join(f"{ticket_id} depends on {and_list(on)}" for ticket_id, on in needs.items())
    belong = "belongs" if len({i for on in needs.values() for i in on}) == 1 else "belong"
    raise TicketError(f"{each}, which {belong} to {feature_id}. Change {and_list(needs)} first")


def check_discardable(project: str, feature_id: str, *, projects_dir: Path) -> Drafts:
    """What goes with the feature; TicketError with the reason when it can't be discarded."""
    drafts = feature_drafts(project, feature_id, projects_dir=projects_dir)
    run_data = project_run_data(project, projects_dir=projects_dir)
    plan, listing = plan_in(run_data), list_tickets(project, projects_dir=projects_dir)
    here = tickets_of(Plan(run_data))
    # Beside another brief of the repository, its approved tickets belong to that one.
    approved = not drafts.committed and any(
        ticket.meta.feature == feature_id and ticket.meta.status != "draft"
        for ticket in (*listing.tickets, *here.tickets)
    )
    if approved or (drafts.committed and not drafts.briefs):
        raise TicketError(APPROVED.format(feature_id))
    if here.invalid:
        files = [f"tickets/{file.file_name}" for file in here.invalid]
        names = and_list([name if name.isprintable() else repr(name) for name in files])
        them = "it" if len(files) == 1 else "them"
        raise TicketError(
            f"{names} can't be read and may belong to {feature_id}. Fix or remove {them} first"
        )
    if problem := link_problem(run_data, [*drafts.paths, *drafts.writes]):
        raise TicketError(problem)
    kept = [t for t in here.tickets if not _is_draft_of(t, feature_id)]
    kept += [ticket for ticket in listing.tickets if ticket.approved]
    # A number that an approved ticket has too stays taken.
    theirs = plan.committed.ticket_names() if plan.committed is not None else []
    stay = {ticket.id for ticket in kept} | {name.partition("-")[0] for name in theirs}
    _check_needed(feature_id, sorted(kept, key=lambda t: id_key(t.id)), {*drafts.tickets} - stay)
    return drafts


def discard_feature(
    project: str,
    feature_id: str,
    edited: Collection[str],
    *,
    projects_dir: Path,
    check: Callable[[], object] = lambda: None,
) -> Drafts:
    """Remove the feature's drafts and put the UI draft back as it was, all or nothing, and say
    which went. ``edited`` are the edited
    ones that the user agreed to lose; TicketError when they aren't the present ones, and when
    the feature can't be discarded. ``check`` raises while other work forbids it; it is called
    under the lock."""
    run_data = project_run_data(project, projects_dir=projects_dir)
    with ticket_files_lock(run_data):
        drafts = check_discardable(project, feature_id, projects_dir=projects_dir)
        check()
        if {*edited} != {*drafts.edited}:
            raise TicketError(CHANGED.format(feature_id))
        try:
            replace_all(drafts.writes, drafts.paths)
        except OSError as exc:
            raise TicketError(f"cannot discard {feature_id}; nothing changed: {exc}") from exc
    return drafts
