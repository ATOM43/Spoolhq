"""Request and response models of the ticket endpoints."""

from collections.abc import Sequence
from dataclasses import asdict
from typing import Literal

from pydantic import BaseModel, Field

from spoolhq.api.schemas.runs import AttemptView, Reject, ResolutionView, RunView, UnverifiedView
from spoolhq.services.runloop import HistoryKind, JudgedItem, MainCases, TicketRuns, Withdrawn
from spoolhq.services.runs import Mark, TicketActivity
from spoolhq.services.tickets import DoneItem, InvalidTicket, Ticket, TicketMeta


class TicketActivityView(BaseModel):
    attempts: int
    tokens: int
    """Tokens of attempts without a cost (subscription backends)."""
    cost_micro_usd: int | None
    """Summed cost of attempts with one (API-key backends); null if none."""
    run_id: int | None
    """The ticket's latest run."""
    reason: str | None
    """That run's reason: why it is blocked or waits for approval."""
    marks: list[Mark] = []
    """Who stepped in, in display order: ``resolver`` changed it, it merged ``unverified``,
    a person ``unblocked`` it, or it merged after a rejection (``review_fixed``)."""

    @classmethod
    def of(cls, activity: TicketActivity) -> "TicketActivityView":
        return cls(**asdict(activity))


class TicketView(BaseModel):
    id: str
    file_name: str
    meta: TicketMeta
    """The frontmatter."""
    body: str
    """Everything after the frontmatter, exactly as stored."""
    done_when: list[DoneItem]
    """The body's "Done when" items, as the gates and the reviewer read them."""
    activity: TicketActivityView | None = None
    """In the list only: the ticket's runs so far; null before its first run."""
    warnings: list[str] | None = None
    """After a save only (null otherwise): the ``allow_deletions`` globs that match no
    file in the repo yet, and the ``inputs`` that aren't committed or are empty."""
    acceptance_cases: int | None = None
    """In the list only: how many acceptance cases the ticket has; null with none."""
    unblock_queued: bool = False
    """In the list and the detail: it is blocked and waits for its turn to be unblocked."""

    @classmethod
    def of(
        cls,
        ticket: Ticket,
        activity: TicketActivity | None = None,
        warnings: list[str] | None = None,
    ) -> "TicketView":
        return cls(
            id=ticket.id,
            file_name=ticket.file_name,
            meta=ticket.meta,
            body=ticket.body,
            done_when=ticket.done_when,
            activity=TicketActivityView.of(activity) if activity else None,
            warnings=warnings,
        )


class TicketAttemptView(AttemptView):
    run_id: int


class TicketGitView(BaseModel):
    branch: str | None
    """The ticket's local branch, while it exists."""
    commits: int | None
    """Commits on that branch ahead of the default branch."""
    diff_lines: int | None
    """Lines those commits add and remove."""
    commit: str | None
    """The squash commit on the default branch, once merged."""
    commit_url: str | None
    """That commit on GitHub, with a GitHub remote."""
    tag: str | None
    pr_number: int | None
    pr_url: str | None
    pr_state: Literal["open", "merged", "closed"] | None
    pr_checked_at: str | None
    """When the project's open pull requests were last checked (this daemon's run)."""


class DeclinedView(BaseModel):
    item: int
    """The "Done when" item, numbered from 1."""
    reason: str
    """Why no case can check it; the acceptance gate reports it ``not_checked``."""


class WithdrawnView(BaseModel):
    case: str
    item: int
    """The "Done when" item it checks, numbered from 1."""
    reason: str
    """The case rule it breaks."""


class AcceptanceView(BaseModel):
    """The ticket's acceptance case file on the default branch."""

    path: str
    """Repo-relative; edit it there before the ticket runs."""
    text: str
    cases: int
    error: str | None
    """Why the file doesn't parse; the ticket can't run until it is fixed."""
    declined: list[DeclinedView] = []
    """The items the authoring pass found no case could check, and why."""
    withdrawn: list[WithdrawnView] = []
    """The cases SpoolHQ won't run, as the file and the ticket are now (T94)."""


class HistoryTextView(BaseModel):
    label: str
    text: str
    """Untrusted plain text, at most 2,000 characters."""


class HistoryEntryView(BaseModel):
    """One thing that happened to the ticket (T116)."""

    ts: str
    run_id: int
    attempt: int | None
    """The run's latest attempt at that time; null before its first."""
    kind: HistoryKind
    title: str
    """The entry in one line, untrusted plain text."""
    texts: list[HistoryTextView]


class TicketDetail(TicketView):
    """``GET …/tickets/{id}``: the ticket with its latest run, attempts and git state."""

    run: RunView | None
    """The latest run: its reason, the merge-policy rules that fired, its pull request."""
    attempts: list[TicketAttemptView]
    """Every attempt of the ticket, oldest first."""
    git: TicketGitView
    review_retries_left: int | None = None
    """The latest run's review retries left, for "1 review retry left"."""
    acceptance: AcceptanceView | None = None
    """Its acceptance cases; null before they are written."""
    resolutions: list[ResolutionView] = []
    """What the block resolver did to the ticket, over every run (T95)."""
    unverified: list[UnverifiedView] = []
    """The items the latest run went on to the merge with, unverified (T114)."""
    judged: list["JudgedItemView"] = []
    """The "Done when" items with the resolver's corrections and the last verdicts."""
    history: list[HistoryEntryView] = []
    """What happened over every run, oldest first: at most the newest 100 (T116)."""
    history_hidden: int = 0
    """How many older entries ``history`` leaves out."""

    @classmethod
    def of_runs(
        cls,
        view: TicketView,
        runs: TicketRuns,
        cases: MainCases | None = None,
        withdrawn: Sequence[Withdrawn] = (),
        judged: Sequence[JudgedItem] = (),
    ) -> "TicketDetail":
        return cls(
            judged=[JudgedItemView(**asdict(item)) for item in judged],
            **view.model_dump(),
            run=RunView.of(runs.run) if runs.run else None,
            attempts=[
                TicketAttemptView(**AttemptView.of(a).model_dump(), run_id=a.run_id)
                for a in runs.attempts
            ],
            git=TicketGitView(**asdict(runs.git)),
            review_retries_left=runs.review_retries_left,
            resolutions=[ResolutionView.of(r) for r in runs.resolutions],
            unverified=[UnverifiedView(**asdict(u)) for u in runs.unverified],
            history=[HistoryEntryView(**asdict(entry)) for entry in runs.history.entries],
            history_hidden=runs.history.hidden,
            acceptance=AcceptanceView(
                path=cases.path,
                text=cases.text,
                cases=len(cases.cases),
                error=cases.error,
                declined=[DeclinedView(item=d.item, reason=d.reason) for d in cases.declined],
                withdrawn=[
                    WithdrawnView(case=w.case, item=w.item, reason=w.reason) for w in withdrawn
                ],
            )
            if cases
            else None,
        )


class JudgedItemView(BaseModel):
    """A "Done when" item as it is judged. The texts are untrusted."""

    text: str
    """With the resolver's correction, if it made one."""
    before: str | None
    """The ticket file's text, when the resolver corrected the item; else null."""
    check: str | None
    result: Literal["met", "not_met", "not_checked"] | None
    """The last review's verdict on this text; null when none has judged it."""
    reason: str | None


class InvalidTicketView(BaseModel):
    file_name: str
    errors: list[str]

    @classmethod
    def of(cls, invalid: InvalidTicket) -> "InvalidTicketView":
        return cls(file_name=invalid.file_name, errors=invalid.errors)


class TicketList(BaseModel):
    tickets: list[TicketView]
    invalid: list[InvalidTicketView]
    """Files that don't load, whatever the filters."""


class TicketUpdate(BaseModel):
    meta: TicketMeta
    body: str = Field(max_length=900_000)


class Note(Reject):
    reset_retries: bool = True
    """Give the run its full gate and review retries again."""
