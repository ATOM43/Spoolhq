"""Unattended mode (T76): ``run all`` grants the pauses that only ask a person, blocks
the seven deterministic rules ticket by ticket and carries on, pauses at a spend
ceiling, and ends with a summary of every ticket."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import Delivery, RunLoop
from spoolhq.services.runs import EventKind, RunLog, RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket, save_ticket
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts, write_ticket

KEY = "sk-ant-" + "api03-Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
SKIPPED_TEST = "import pytest\n\n\n@pytest.mark.skip\ndef test_x():\n    pass\n"
IDS = ("T01", "T02", "T03")


def configure(projects_dir: Path, unattended: bool = True, **run: Any) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.run.unattended = unattended
    for key, value in run.items():
        setattr(settings.run, key, value)
    save_project(settings, projects_dir=projects_dir)


def status(projects_dir: Path, ticket_id: str) -> str:
    return load_ticket("demo", ticket_id, projects_dir=projects_dir).meta.status


def log_of(registry: RunRegistry) -> RunLog:
    return registry.get("demo").run_log


def phases(log: RunLog) -> list[dict[str, Any]]:
    return [e.payload for e in log.events_since(0, limit=100_000) if e.kind is EventKind.RUN_PHASE]


def summaries(log: RunLog) -> list[dict[str, Any]]:
    return [p["summary"] for p in phases(log) if p["phase"] == "summary"]


def outcomes(summary: dict[str, Any]) -> dict[str, str]:
    return {row["ticket_id"]: row["outcome"] for row in summary["tickets"]}


def run_all(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    files: Sequence[dict[str, str]],
    verdicts: Sequence[str],
) -> RunLoop:
    """``run all`` with one implementer run per entry of ``files`` and one review per
    verdict, merging locally through the real merge policy."""
    loop, _ = make_loop(
        [transcripts.implement(f) for f in files],
        [transcripts.review(v) for v in verdicts],
        integrator=Delivery(clock=clock),
    )
    loop.start("demo", "all")
    loop.wait("demo")
    return loop


def own_files(ticket_id: str) -> dict[str, str]:
    return {f"{ticket_id.lower()}.py": "x = 1\n"}


@pytest.mark.integration
def test_three_tickets_merge_with_no_input(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir)
    loop = run_all(make_loop, transcripts, clock, [own_files(t) for t in IDS], ["approve"] * 3)

    assert [status(projects_dir, t) for t in IDS] == ["done"] * 3
    [summary] = summaries(log_of(registry))
    assert outcomes(summary) == dict.fromkeys(IDS, "merged")
    assert all(row["attempts"] == 1 and row["tokens"] > 0 for row in summary["tickets"])
    assert summary["ceilings"]["hit"] is None
    # `spool run all` prints the phase lines of runs/current; the summary is the last.
    assert loop.current("demo").phases[-1][1].startswith("unattended run summary:\n  T01 merged")


@pytest.mark.integration
def test_review_required_merges_without_a_pause_and_names_the_waived_rule(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir)
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    ticket.meta.review_required = True
    save_ticket("demo", ticket, projects_dir=projects_dir)

    run_all(make_loop, transcripts, clock, [own_files(t) for t in IDS], ["approve"] * 3)

    assert status(projects_dir, "T01") == "done"
    run = log_of(registry).list_runs(ticket_id="T01")[0]
    assert run.policy is not None and run.policy["mode"] == "direct"
    waived = {"rule": "review_required", "detail": "the ticket is marked review_required"}
    assert run.policy["waived"] == [{**waived, "by": "unattended"}]
    texts = [p["text"] for p in phases(log_of(registry))]
    line = "T01 · unattended · review_required (the ticket is marked review_required)"
    assert f"{line} granted by unattended mode" in texts


NEVER_GRANTED = [
    "protected_paths",
    "new_dependencies",
    "secret_scan",
    "test_guard",
    "repo_safety",
    "needs_human",
    "unanchored_criteria",
]


def block_t02(rule: str, projects_dir: Path) -> tuple[dict[str, str], list[str], str]:
    """T02's files, the three tickets' verdicts and the start of T02's reason."""
    verdicts = ["approve"] * 3
    files = own_files("T02")
    held = "T02 needs you: "
    if rule == "protected_paths":
        files, reason = {".github/workflows/ci.yml": "on: push\n"}, held + "protected_paths"
    elif rule == "new_dependencies":
        settings = load_project("demo", projects_dir=projects_dir)
        settings.merge_policy.protected_paths = []  # manifests are protected by default
        save_project(settings, projects_dir=projects_dir)
        files, reason = {"requirements.txt": "requests==2.32.0\n"}, held + "new_dependencies"
    elif rule == "needs_human":
        verdicts[1], reason = "needs_human", held + "needs_human"
    elif rule == "unanchored_criteria":
        ticket = load_ticket("demo", "T02", projects_dir=projects_dir)
        ticket.meta.unanchored_criteria = True
        save_ticket("demo", ticket, projects_dir=projects_dir)
        reason = held + "unanchored_criteria"
    elif rule == "repo_safety":
        files[".claude/settings.json"] = '{"allow": ["Bash"]}'
        verdicts, reason = verdicts[:2], "The agent changed agent settings"
    else:  # the gates: no retry, so the first refusal blocks
        settings = load_project("demo", projects_dir=projects_dir)
        settings.limits.gate_retries = 0
        save_project(settings, projects_dir=projects_dir)
        if rule == "secret_scan":
            files["config.py"] = f'API = "{KEY}"\n'
        else:
            files["tests/test_t02.py"] = SKIPPED_TEST
        verdicts, reason = verdicts[:2], "gates failed after 0 retries"
    return files, verdicts, reason


@pytest.mark.integration
@pytest.mark.parametrize("rule", NEVER_GRANTED)
def test_each_never_granted_rule_blocks_its_ticket_and_the_run_carries_on(
    rule: str,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir)
    files, verdicts, reason = block_t02(rule, projects_dir)

    run_all(make_loop, transcripts, clock, [own_files("T01"), files, own_files("T03")], verdicts)

    assert status(projects_dir, "T01") == status(projects_dir, "T03") == "done"
    assert status(projects_dir, "T02") in ("blocked", "awaiting_approval")
    [summary] = summaries(log_of(registry))
    assert outcomes(summary) == {"T01": "merged", "T02": "blocked", "T03": "merged"}
    assert summary["tickets"][1]["reason"].startswith(reason)
    if rule in ("secret_scan", "test_guard"):
        assert summary["tickets"][1]["reason"].endswith(rule.replace("_", " "))


@pytest.mark.integration
def test_a_rule_in_unattended_allow_is_granted_and_logged_as_configured(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir, unattended_allow=["protected_paths"])
    ci = {".github/workflows/ci.yml": "on: push\n"}

    run_all(
        make_loop, transcripts, clock, [ci, own_files("T02"), own_files("T03")], ["approve"] * 3
    )

    assert [status(projects_dir, t) for t in IDS] == ["done"] * 3
    run = log_of(registry).list_runs(ticket_id="T01")[0]
    assert run.policy is not None
    assert run.policy["waived"] == [
        {"rule": "protected_paths", "detail": ".github/workflows/ci.yml", "by": "configuration"}
    ]
    texts = [p["text"] for p in phases(log_of(registry))]
    line = "T01 · unattended · protected_paths (.github/workflows/ci.yml)"
    assert f"{line} granted by run.unattended_allow" in texts


@pytest.mark.integration
def test_a_blocked_tickets_dependent_is_not_reached_and_not_retried(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    project: Path,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir)
    write_ticket(project, "T03", deps=["T02"])
    files, verdicts, _ = block_t02("repo_safety", projects_dir)

    run_all(make_loop, transcripts, clock, [own_files("T01"), files], verdicts[:1])

    assert [status(projects_dir, t) for t in IDS] == ["done", "blocked", "ready"]
    assert log_of(registry).list_runs(ticket_id="T03") == []
    [summary] = summaries(log_of(registry))
    assert [row["ticket_id"] for row in summary["tickets"]] == list(IDS)  # each exactly once
    t03 = summary["tickets"][2]
    assert (t03["outcome"], t03["reason"], t03["attempts"]) == (
        "not_reached",
        "waits on T02 (blocked)",
        0,
    )


@pytest.mark.integration
def test_the_token_ceiling_pauses_the_run_and_a_resume_continues(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir, budget_tokens=100)  # one ticket's spend reaches it
    loop = run_all(make_loop, transcripts, clock, [own_files(t) for t in IDS], ["approve"] * 3)

    log = log_of(registry)
    assert [status(projects_dir, t) for t in IDS] == ["done", "running", "ready"]
    paused = log.list_runs(ticket_id="T02")[0]
    assert paused.status is RunStatus.PAUSED
    assert paused.reason is not None and paused.reason.startswith("run.budget_tokens reached")
    summary = summaries(log)[-1]
    assert summary["ceilings"]["hit"] == "budget_tokens"
    assert outcomes(summary) == {"T01": "merged", "T02": "not_reached", "T03": "not_reached"}

    loop.resume("demo")  # a new budget window: T02 runs, then the ceiling stops T03
    loop.wait("demo")
    assert [status(projects_dir, t) for t in IDS] == ["done", "done", "running"]
    loop.resume("demo")
    loop.wait("demo")
    assert [status(projects_dir, t) for t in IDS] == ["done"] * 3
    assert outcomes(summaries(log)[-1]) == dict.fromkeys(IDS, "merged")


@pytest.mark.integration
def test_without_unattended_a_person_is_asked_and_run_all_stops(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir, unattended=False, budget_tokens=1)
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    ticket.meta.review_required = True
    ticket.meta.unanchored_criteria = True
    save_ticket("demo", ticket, projects_dir=projects_dir)

    run_all(make_loop, transcripts, clock, [own_files(t) for t in IDS], ["approve"] * 3)

    assert [status(projects_dir, t) for t in IDS] == ["awaiting_approval", "ready", "ready"]
    run = log_of(registry).list_runs(ticket_id="T01")[0]
    assert run.policy == {
        "mode": "approval",
        "rules": [{"rule": "review_required", "detail": "the ticket is marked review_required"}],
    }
    assert summaries(log_of(registry)) == []
