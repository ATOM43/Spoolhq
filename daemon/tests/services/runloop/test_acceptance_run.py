"""Acceptance cases through whole runs: written and committed before the worktree, items
the pass declines reported not_checked, run as their own gate, and guarded against the
implementer."""

import json
import shlex
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.gates import GateRun, GateStatus, parse_case_file
from spoolhq.services.git import GitError, WorktreeManager
from spoolhq.services.projects import Project, load_project, save_project
from spoolhq.services.runloop import LocalIntegrator, RunLoopError, acceptance
from spoolhq.services.runs import RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket, parse_ticket
from tests.conftest import fake_tool_cmd, run_git
from tests.services.gates.test_acceptance import app
from tests.services.runloop.conftest import (
    PASSING,
    REVIEW_TOOLS,
    TICKET,
    LoopFactory,
    ManualClock,
    Transcripts,
    _assistant,
    _init,
    _result,
    gate_result,
)
from tests.services.runloop.test_notes_files import loop_prompts, outcome, run
from tests.services.runloop.test_quality import gates_json
from tests.services.runloop.test_unattended import configure

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

CASES = "tests/acceptance/T01.yaml"
PASS = fake_tool_cmd("pass")


def case(name: str, item: int, stdout: str = "3 passed") -> dict[str, Any]:
    command = {"argv": shlex.split(PASS), "stdout": stdout}
    return {"name": name, "item": item, "asserts": [1], "command": command}


def cases_yaml(*found: dict[str, Any]) -> str:
    """A file body whose cases each prove their item's one assertion."""
    items = [{"item": n, "assertions": ["holds"]} for n in sorted({c["item"] for c in found})]
    return f"items: {json.dumps(items)}\ncases: {json.dumps(list(found))}\n"


GOOD = cases_yaml(case("hello exists", 1), case("a test covers hello", 2))


@pytest.fixture(autouse=True)
def test_command(project: Path, projects_dir: Path) -> None:
    """``commands.test`` set, so command cases may run it."""
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = PASS
    save_project(settings, projects_dir=projects_dir)


def generated(workspace: Path, extra: str = "") -> None:
    """Mark T01 as a planner-generated ticket (it has a ``needs_examples`` key)."""
    path = workspace / "tickets" / "T01-say-hello.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("estimate_h: 1\n", f"estimate_h: 1\nneeds_examples: ''\n{extra}"))


def author(transcripts: Transcripts, body: str, cache_reads: int = 0) -> Path:
    """The authoring pass's answer: a ``<cases>`` block, and no file written."""
    text = f"Written.\n<cases>\n{body}</cases>"
    return transcripts._write(
        [
            _init(REVIEW_TOOLS),
            _assistant([{"type": "text", "text": text}], 300, "a1", cache_reads),
            _result(text, 300, cache_reads=cache_reads),
        ]
    )


def acceptance_row(registry: RunRegistry, index: int = 0) -> dict[str, Any]:
    results: list[dict[str, Any]] = gates_json(registry, index)["results"]  # type: ignore[assignment]
    return next(r for r in results if r["name"] == "acceptance")


def ticket_status(projects_dir: Path) -> str:
    return load_ticket("demo", "T01", projects_dir=projects_dir).meta.status


def test_a_generated_tickets_cases_are_on_main_before_its_worktree_exists(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generated(project)
    seen: list[str] = []
    create = WorktreeManager.create

    def spy(self: WorktreeManager, *args: Any, **kwargs: Any) -> Any:
        seen.append(run_git(repo, "log", "-1", "--format=%s", "main"))
        seen.append(run_git(repo, "show", f"main:{CASES}"))
        return create(self, *args, **kwargs)

    monkeypatch.setattr(WorktreeManager, "create", spy)
    loop, _ = make_loop(
        [author(transcripts, GOOD), transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)

    assert seen[0].strip() == "spool: T01 acceptance cases"
    assert seen[1].startswith("# Acceptance cases for T01, committed by SpoolHQ")
    assert "name: a test covers hello" in seen[1]
    status, _, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.DONE, [("initial", "approved")])
    row = acceptance_row(registry)
    assert (row["status"], row["command"]) == ("passed", "acceptance cases")
    assert f"`{CASES}`" in loop_prompts(loop)[1]  # the implementer is told, after authoring
    assert "Make them pass without editing them" in loop_prompts(loop)[1]
    assert run_git(repo, "status", "--porcelain") == ""


def test_a_ticket_whose_items_are_all_declined_runs_and_reports_why_not_checked(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    project: Path,
) -> None:
    generated(project)
    answer = (
        "cases: []\ndeclined:\n  - {item: 1, reason: it names no interface}\n"
        "  - {item: 2, reason: it is about how the tests are written}\n"
    )
    loop, _ = make_loop(
        [author(transcripts, answer), transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)

    status, _, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.DONE, [("initial", "approved")])
    committed = run_git(repo, "show", f"main:{CASES}")
    assert "reason: it names no interface" in committed
    row = acceptance_row(registry)
    assert (row["status"], row["excerpt"]) == (
        "not_checked",
        "left to the reviewer: Done when item 1: it names no interface\n"
        "left to the reviewer: Done when item 2: it is about how the tests are written",
    )
    assert (
        row["command"]
        == "acceptance cases: 0 items with cases, 2 declined and left to the reviewer"
    )


def test_a_declined_item_beside_a_case_still_runs_the_case(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    project: Path,
) -> None:
    generated(project)
    loop, _ = make_loop(
        [author(transcripts, cases_yaml(case("hello exists", 1))), transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    assert "reason: the authoring pass wrote no case for it" in run_git(
        repo, "show", f"main:{CASES}"
    )
    row = acceptance_row(registry)
    assert (row["status"], row["command"]) == (
        "passed",
        "acceptance cases: 1 item with cases, 1 declined and left to the reviewer",
    )
    assert row["excerpt"] == (
        "left to the reviewer: Done when item 2: the authoring pass wrote no case for it"
    )


def test_an_unanchored_ticket_is_not_authored_and_reports_not_checked(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    project: Path,
) -> None:
    generated(project, "unanchored_criteria: true\n")
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    row = acceptance_row(registry)
    assert row["status"] == "not_checked"
    assert row["excerpt"] == (
        "not checked: T01 carries unanchored_criteria, so no acceptance cases exist"
    )


def test_a_ticket_with_no_cases_reports_not_checked_and_proceeds(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
) -> None:
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    row = acceptance_row(registry)
    assert (row["status"], row["excerpt"]) == (
        "not_checked",
        "not checked: T01 has no acceptance cases",
    )
    assert row["status"] != "passed"
    assert "Acceptance cases" not in loop_prompts(loop)[0]


def committed_cases(repo: Path, body: str = GOOD) -> None:
    (repo / "tests" / "acceptance").mkdir(parents=True)
    # Bytes, not write_text: Windows would write CRLF and the agent's LF restore would differ.
    (repo / CASES).write_bytes(f"ticket: T01\n{body}".encode())
    run_git(repo, "add", "--", CASES)
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", "spool: T01 acceptance cases")


def test_failing_cases_are_their_own_gate_row_and_go_back_as_a_gate_retry(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    committed_cases(repo, cases_yaml(case("hello exists", 1, stdout="hello")))
    loop, _ = make_loop(
        [transcripts.implement()] * 4,
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    status, _, attempts = outcome(registry)
    assert status is RunStatus.BLOCKED
    assert attempts[0] == ("initial", "gates_failed")
    assert loop.agents.reviewer.calls == []  # type: ignore[attr-defined]  # before any review
    results: list[dict[str, Any]] = gates_json(registry)["results"]  # type: ignore[assignment]
    by_name = {r["name"]: r for r in results}
    assert by_name["test"]["status"] == "passed"
    assert by_name["acceptance"]["status"] == "failed"
    assert (
        "✗ hello exists (Done when item 1): stdout doesn't contain 'hello'"
        in (by_name["acceptance"]["excerpt"])
    )
    assert "stdout doesn't contain 'hello'" in loop_prompts(loop)[1]


def test_a_partly_covered_item_reaches_the_reviewer_with_what_the_gate_proved(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    items = [{"item": 1, "assertions": ["hello exists", "it is documented"]}]
    body = f"items: {json.dumps(items)}\ncases: {json.dumps([case('hello runs', 1)])}\n"
    committed_cases(repo, body)
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)

    assert acceptance_row(registry)["status"] == "passed"
    [(prompt, _policy)] = loop.agents.reviewer.calls  # type: ignore[attr-defined]
    assert '(partly checked by the gates: acceptance passed, case "hello runs", proving 1' in prompt
    assert '   - proved by the gate, case "hello runs": hello exists\n' in prompt
    assert "   - left for you to judge: it is documented\n" in prompt
    assert run_git(repo, "show", f"main:{CASES}") == f"ticket: T01\n{body}"  # never rewritten


def test_an_agent_changing_its_cases_goes_back_as_a_retry(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    committed_cases(repo)
    loosened = f"ticket: T01\n{cases_yaml(case('hello exists', 1, stdout=' '))}"
    loop, _ = make_loop(
        [
            transcripts.implement({CASES: loosened, "hello.py": "x = 1\n"}),
            transcripts.implement({CASES: f"ticket: T01\n{GOOD}"}),  # puts them back
        ],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    status, _, attempts = outcome(registry)
    assert status is RunStatus.DONE, outcome(registry)
    assert attempts[0] == ("initial", "error")
    assert f"The agent changed its acceptance cases: {CASES}" in loop_prompts(loop)[1]
    assert run_git(repo, "show", f"main:{CASES}") == f"ticket: T01\n{GOOD}"
    assert run_git(repo, "status", "--porcelain") == ""


def test_an_invalid_case_file_on_main_holds_a_generated_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    project: Path,
) -> None:
    generated(project)
    committed_cases(repo, "cases: [{name: x}]\n")
    loop, _ = make_loop([transcripts.implement()])
    with pytest.raises(RunLoopError, match="is invalid"):  # no agent needed: said at once
        loop.start("demo", "next")
    status, reason, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.AWAITING_APPROVAL, [])
    assert f"{CASES} on main is invalid (cases.0.item: Field required" in (reason or "")
    assert loop.agents.implementer.calls == []  # type: ignore[attr-defined]


def test_acceptance_is_skipped_when_smoke_failed(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, repo: Path
) -> None:
    committed_cases(repo)
    smoke_failed = GateRun((*PASSING.results, gate_result("smoke", GateStatus.FAILED)))
    loop, _ = make_loop([transcripts.implement()] * 4, gates=[smoke_failed] * 4)
    run(loop)
    row = acceptance_row(registry)
    assert (row["status"], row["excerpt"]) == ("skipped", "skipped: smoke failed")


def test_a_commit_that_fails_blocks_the_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generated(project)

    def refuse(*_args: object, **_kwargs: object) -> str:
        raise GitError("main checkout has uncommitted changes")

    monkeypatch.setattr(acceptance, "commit_files", refuse)
    loop, _ = make_loop([author(transcripts, GOOD)])
    run(loop)
    status, reason, _ = outcome(registry)
    assert status is RunStatus.BLOCKED
    assert reason == ("cannot commit T01's acceptance cases: main checkout has uncommitted changes")
    assert ticket_status(projects_dir) == "blocked"


def test_an_authoring_pass_that_raises_holds_the_ticket_instead_of_a_stuck_run(
    make_loop: LoopFactory, registry: RunRegistry, project: Path, projects_dir: Path
) -> None:
    generated(project)
    loop, _ = make_loop([])  # the fake runner has no transcript left: it raises
    run(loop)
    status, reason, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.AWAITING_APPROVAL, [])
    assert "the authoring pass failed: " in (reason or "")
    assert f"write {CASES} on main yourself, then approve it to try again" in (reason or "")
    assert ticket_status(projects_dir) == "awaiting_approval"

    released = loop.approve("demo", "T01")
    assert released.status is RunStatus.CANCELLED
    assert ticket_status(projects_dir) == "ready"


def test_an_answer_invalid_twice_holds_the_ticket(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, project: Path
) -> None:
    generated(project)
    loop, _ = make_loop([author(transcripts, "cases: ["), author(transcripts, "cases: [")])
    run(loop)
    status, reason, _ = outcome(registry)
    assert status is RunStatus.AWAITING_APPROVAL
    assert "the authoring pass's answer was invalid: " in (reason or "")


def test_a_command_the_tickets_interface_declares_runs_as_a_case(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    project: Path,
) -> None:
    generated(project)
    declared = fake_tool_cmd("print-env")  # not one of the project's commands
    path = project / "tickets" / "T01-say-hello.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("## Done when", f"## Interface\n- `{declared}` → prints it\n\n## Done when"),
        encoding="utf-8",
    )
    found = {
        "name": "env",
        "item": 1,
        "asserts": [1],
        "command": {"argv": shlex.split(declared), "stdout": "="},
    }
    loop, _ = make_loop(
        [author(transcripts, cases_yaml(found)), transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    assert acceptance_row(registry)["status"] == "passed"


def test_review_cases_come_from_the_worktree_case_file(tmp_path: Path) -> None:
    from spoolhq.services.gates import case_path
    from spoolhq.services.runloop.acceptance import review_cases

    project = Project.model_construct(name="p", repo=str(tmp_path))  # no git needed
    file = tmp_path / case_path(project.gates.acceptance_dir, "T11")
    file.parent.mkdir(parents=True)
    file.write_text(
        "ticket: T11\ncases: []\ndeclined:\n- {item: 2, reason: a}\n- {item: 4, reason: b}\n",
        encoding="utf-8",
    )
    ticket, other = (
        parse_ticket(TICKET.format(id=i, title="t", deps="", status="ready"), f"{i}-t.md")
        for i in ("T11", "T99")
    )
    assert review_cases(tmp_path, project, ticket) == ({2, 4}, (), (), frozenset())
    assert review_cases(tmp_path, project, other) == (frozenset(), (), (), frozenset())


@pytest.mark.parametrize("failed_first", [False, True])
def test_an_emoji_in_an_answer_is_committed_and_read_back(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    project: Path,
    failed_first: bool,
) -> None:
    generated(project)
    found = case("a café says 🎉", 1)
    items = [{"item": 1, "assertions": ["prints 🎉 and é"]}]
    # Written raw, as a model writes it: json.dumps would escape it here already.
    body = (
        f"items: {json.dumps(items, ensure_ascii=False)}\n"
        f"cases: {json.dumps([found], ensure_ascii=False)}\n"
    )
    first = [author(transcripts, "cases: [")] if failed_first else []
    loop, _ = make_loop(
        [*first, author(transcripts, body), transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    parsed = parse_case_file(run_git(repo, "show", f"main:{CASES}"), "T01")
    assert [c.name for c in parsed.cases] == ["a café says 🎉"]
    assert parsed.items[0].assertions == ["prints 🎉 and é"]


def test_cases_that_each_assume_an_empty_app_pass_at_the_first_attempt(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    projects_dir: Path,
    tmp_path: Path,
) -> None:
    """T177: they ran against one app, so each counted the loans of those before it, and the
    resolver then made them depend on each other."""
    configure(projects_dir, resolve_blocks=True)
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.start = app("serve", tmp_path / "pids")
    save_project(settings, projects_dir=projects_dir)
    loans = []
    for item, book in enumerate(("Dune", "Emma"), 1):
        step = {"method": "POST", "path": "/api/things", "body": {"book": book}}
        http = {"method": "GET", "path": "/api/things", "status": 200, "json": [{"book": book}]}
        loans.append({**case(f"lends {book}", item), "http": {"before": [step], **http}})
        del loans[-1]["command"]
    committed_cases(repo, cases_yaml(*loans))
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    status, _, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.DONE, [("initial", "approved")])
    assert acceptance_row(registry)["status"] == "passed"
    assert len(loop_prompts(loop)) == 1  # the implementer's; the resolver would be a second
