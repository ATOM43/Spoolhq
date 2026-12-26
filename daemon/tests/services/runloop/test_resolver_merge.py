"""A resolver-touched ticket and ``run.unattended_allow: [resolver_touched]``: what merges
without a person, and what still doesn't. The resolver is a ``FakeRunner`` answer."""

from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import Delivery, RunLoop, describe_resolutions, judged_items
from spoolhq.services.runs import RunRegistry
from spoolhq.services.tickets import load_ticket
from tests.conftest import commit_file
from tests.services.runloop.conftest import (
    LoopFactory,
    ManualClock,
    Transcripts,
    failing,
    write_ticket,
)
from tests.services.runloop.test_acceptance_run import PASS, case, cases_yaml
from tests.services.runloop.test_resolver import (
    CASES,
    ITEM_EDIT,
    REASONS,
    REJECT,
    answer,
    found,
)
from tests.services.runloop.test_unattended import (
    configure,
    log_of,
    outcomes,
    own_files,
    phases,
    status,
    summaries,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

ALLOW = ["resolver_touched"]
MET = (True, True, True)
CI = {".github/workflows/ci.yml": "on: push\n"}


@pytest.fixture
def chain(project: Path) -> None:
    """T02 depends on T01, the ticket the resolver changes; T03 on T02."""
    write_ticket(project, "T02", deps=["T01"])
    write_ticket(project, "T03", deps=["T02"])


def resolve_t01(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    *,
    first: tuple[bool, bool, bool] = REJECT,
    last: tuple[bool, bool, bool] = MET,
    files: dict[str, str] | None = None,
) -> tuple[RunLoop, FakeRunner]:
    """``run all``: T01 blocks on its review, the resolver rewords item 1, and the next
    attempts write ``files`` and are reviewed as ``last``; T02 and T03 are approved."""
    after = transcripts.implement(files or {"hello.py": "x = 2\n"})
    work = [transcripts.implement(), transcripts.implement(), answer(transcripts, ITEM_EDIT)]
    where = next(iter(files or {"hello.py": ""}))
    reviews = [transcripts.review("x", first, REASONS)] * 2
    work += [after] * (1 if last == MET else 2)
    reviews += [transcripts.review("x", last, REASONS, file=where)] * (1 if last == MET else 2)
    for tid in ("T02", "T03"):
        work.append(transcripts.implement(own_files(tid)))
        reviews.append(transcripts.review("approve", file=f"{tid.lower()}.py"))
    reviewer = FakeRunner(reviews)
    loop, _ = make_loop(work, reviewer, integrator=Delivery(clock=clock))
    loop.start("demo", "all")
    loop.wait("demo")
    return loop, reviewer


@pytest.mark.usefixtures("chain")
def test_without_the_flag_it_waits_and_so_do_its_dependents(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, resolve_blocks=True)
    resolve_t01(make_loop, transcripts, clock)
    [summary] = summaries(log_of(registry))
    assert outcomes(summary) == {"T01": "awaiting_approval", "T02": "ready", "T03": "ready"}
    assert "resolver_touched (SpoolHQ's resolver changed item 1)" in summary["tickets"][0]["reason"]
    assert summary["tickets"][1]["reason"] == "not reached: waits on T01 (awaiting_approval)"


@pytest.mark.usefixtures("chain")
def test_with_it_the_ticket_merges_its_dependents_run_and_the_mark_stays(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
) -> None:
    """Its cases prove all of the new item 1, and the reviewer is still the one to judge it."""
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = PASS  # so a case may run it
    save_project(settings, projects_dir=projects_dir)
    (repo / CASES).parent.mkdir(parents=True)
    commit_file(repo, CASES, f"ticket: T01\n{cases_yaml(case('hello exists', 1))}", "cases")
    configure(projects_dir, resolve_blocks=True, unattended_allow=ALLOW)
    _, reviewer = resolve_t01(make_loop, transcripts, clock, first=(True, False, True))
    log = log_of(registry)
    [summary] = summaries(log)
    assert outcomes(summary) == dict.fromkeys(("T01", "T02", "T03"), "done")

    run = log.list_runs(ticket_id="T01")[0]
    detail = "SpoolHQ's resolver changed item 1"
    assert run.policy is not None
    waived = {"rule": "resolver_touched", "detail": detail, "by": "configuration"}
    assert (run.policy["mode"], run.policy["waived"]) == ("direct", [waived])
    said = f"merged without asking: {detail} (both texts: `spool runs show demo {run.id}`)"
    assert [row["reason"] for row in summary["tickets"]] == [said, "", ""]
    text = next(p["text"] for p in phases(log) if p["phase"] == "summary")
    assert f" tokens · {said}\n  T02 done" in text

    assert describe_resolutions(found(registry))[0] == "⚠ Changed by SpoolHQ's resolver"
    assert "1. `hello()` exists in `hello.py` (checked by the gates" in reviewer.calls[1][0]
    assert "1. `hello()` exists\n" in reviewer.calls[2][0]


def test_with_unattended_mode_off_it_waits(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Touched while unattended; the mode is off by the time it would merge."""
    from spoolhq.services.runloop import resolver

    real = resolver.resolve

    def then_attend(ctx: Any, block: str) -> bool:
        changed = real(ctx, block)
        ctx.project.run.unattended = False
        return changed

    monkeypatch.setattr(resolver, "resolve", then_attend)
    configure(projects_dir, resolve_blocks=True, unattended_allow=ALLOW)
    resolve_t01(make_loop, transcripts, clock)
    assert status(projects_dir, "T01") == "awaiting_approval"
    run = log_of(registry).list_runs(ticket_id="T01")[0]
    assert "resolver_touched" in (run.reason or "")


def test_another_rule_still_holds_it_and_is_the_reason(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, resolve_blocks=True, unattended_allow=ALLOW)
    resolve_t01(make_loop, transcripts, clock, files=CI)
    assert status(projects_dir, "T01") == "awaiting_approval"
    reason = log_of(registry).list_runs(ticket_id="T01")[0].reason or ""
    assert reason.startswith("T01 needs you: protected_paths (.github/workflows/ci.yml);")


@pytest.mark.parametrize("fails", ["the review", "a gate"])
def test_a_rejected_review_or_a_failed_gate_still_stops_it(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
    fails: str,
) -> None:
    configure(projects_dir, resolve_blocks=True, unattended_allow=ALLOW)
    if fails == "the review":
        resolve_t01(make_loop, transcripts, clock, last=REJECT)
    else:
        work = [transcripts.implement(), transcripts.implement(), answer(transcripts, ITEM_EDIT)]
        work += [transcripts.implement()] * 5
        bad = failing("tests/t.py::test_a")
        loop, _ = make_loop(work, [], integrator=Delivery(clock=clock), gates=[bad])
        loop.start("demo", "next")
        loop.wait("demo")
    assert [r.status for r in found(registry)] == ["applied"]
    assert status(projects_dir, "T01") == "blocked"
    assert log_of(registry).list_runs(ticket_id="T01")[0].policy is None


def test_a_corrected_item_shows_its_new_text_with_the_verdict_after_the_merge(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
    chain: None,
) -> None:
    configure(projects_dir, resolve_blocks=True, unattended_allow=ALLOW)
    resolve_t01(make_loop, transcripts, clock)
    assert status(projects_dir, "T01") == "done"
    settings = load_project("demo", projects_dir=projects_dir)
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    first, *others = judged_items(settings, log_of(registry), ticket)
    assert first.text == ITEM_EDIT["items"][0]["text"]
    assert (first.before, first.result) == (ticket.done_when[0].text, "met")
    assert [(item.before, item.result) for item in others] == [(None, "met")] * len(others)
    assert [item.text for item in others] == [item.text for item in ticket.done_when[1:]]

    (settings.repo_path / ".git").rename(settings.repo_path / "gone")  # the ticket still shows
    assert judged_items(settings, log_of(registry), ticket)[0].text == ticket.done_when[0].text


def test_items_without_a_review_have_no_verdict(
    make_loop: LoopFactory, projects_dir: Path, registry: RunRegistry
) -> None:
    make_loop([])
    settings = load_project("demo", projects_dir=projects_dir)
    ticket = load_ticket("demo", "T02", projects_dir=projects_dir)
    found = judged_items(settings, log_of(registry), ticket)
    assert [(i.before, i.result, i.reason) for i in found] == [(None, None, None)] * 3
