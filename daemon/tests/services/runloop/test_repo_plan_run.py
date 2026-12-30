"""A plan in the repository from the first word of the spec to a merged ticket (T137), without
a remote and with a local bare repository that stands in for GitHub."""

import json
import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.planner import approve_plan, generate_plan
from spoolhq.services.projects import (
    Commands,
    init_project,
    load_project,
    save_project,
    save_spec,
    spec_text,
    template_description,
)
from spoolhq.services.runloop import Delivery
from spoolhq.services.runs import RunRegistry, RunStatus
from spoolhq.services.scheduler import edit_ticket
from spoolhq.services.tickets import list_tickets, load_ticket
from tests.conftest import (
    GITHUB_URL,
    fake_tool_cmd,
    make_github_remote,
    plan_transcript,
    run_git,
    set_identity,
)
from tests.repo_plan import REPO_PLAN_ENV, SPEC, confirm_now, local_settings, write_local
from tests.services.runloop.conftest import Hooked, LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_plan_beside import planned

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]


def subjects(repo: Path) -> list[str]:
    return run_git(repo, "log", "--format=%s", "main").splitlines()[:-1]


def open_project(name: str, repo: Path, projects_dir: Path, github: bool) -> Path:
    workspace = init_project(name, repo, projects_dir=projects_dir).path
    more = {"git": {"remote": GITHUB_URL}} if github else {}
    write_local(workspace, local_settings(repo, name=name, **more))
    confirm_now(projects_dir, name)
    return workspace


@pytest.fixture(params=[False, True], ids=["local", "github"])
def planned_project(
    request: pytest.FixtureRequest,
    repo: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
    registry: RunRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> Path | None:
    """``hello``: settings, spec and plan made and approved. The bare repository, if any."""
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    bare = make_github_remote(repo, tmp_path / "remote.git") if request.param else None
    open_project("hello", repo, projects_dir, request.param)
    settings = load_project("hello", projects_dir=projects_dir)
    settings.commands = Commands(install=fake_tool_cmd("pass"), test=fake_tool_cmd("pass"))
    save_project(settings, projects_dir=projects_dir)
    save_spec("hello", SPEC, projects_dir=projects_dir)
    drafts = {"tickets": [planned("T01"), planned("T02")]}
    for ticket in drafts["tickets"]:
        ticket["done_when"] = [{"text": "It says hello", "check": "diff"}]
    answer = plan_transcript(tmp_path / "plan.jsonl", drafts, reads=["README.md"], spec=SPEC)
    result = generate_plan(
        "hello",
        FakeRunner(answer),
        projects_dir=projects_dir,
        home=home,
        cancel=threading.Event(),
    )
    assert result.error is None, result.error
    assert approve_plan("hello", projects_dir=projects_dir) == ("T01", "T02")
    assert subjects(repo) == ["docs: approve T01, T02", "docs: edit the shared settings"]
    return bare


def test_a_ticket_is_finished_and_a_second_clone_goes_on(
    planned_project: Path | None,
    repo: Path,
    projects_dir: Path,
    registry: RunRegistry,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    tmp_path: Path,
) -> None:
    def run(name: str, ticket_id: str, file: str) -> None:
        loop, _ = make_loop(
            [transcripts.implement({file: "x = 1\n"})],
            [transcripts.review("approve", (True, True), file=file)],
            integrator=Delivery(clock=clock),
        )
        loop.start(name, ticket_id=ticket_id)
        loop.wait(name, 30)
        latest = registry.get(name).run_log.list_runs()[0]
        assert latest.status is RunStatus.DONE, latest.reason

    plan = run_git(repo, "rev-parse", "main:.spoolhq")
    run("hello", "T01", "a.py")
    assert load_ticket("hello", "T01", projects_dir=projects_dir).meta.status == "done"
    assert run_git(repo, "rev-parse", "main:.spoolhq") == plan  # the status is this machine's
    assert run_git(repo, "status", "--porcelain") == ""

    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "--quiet", str(planned_project or repo), str(clone))
    if planned_project is not None:
        run_git(clone, "config", f"url.{planned_project.as_posix()}.insteadOf", GITHUB_URL)
    set_identity(clone)
    open_project("mate", clone, projects_dir, planned_project is not None)
    seen = [
        (
            {t.id: t.source for t in list_tickets(name, projects_dir=projects_dir).tickets},
            spec_text(name, projects_dir=projects_dir),
            load_project(name, projects_dir=projects_dir).commands,
            template_description(name, projects_dir=projects_dir),
        )
        for name in ("hello", "mate")
    ]
    assert seen[0] == seen[1] and list(seen[0][0]) == ["T01", "T02"]
    run("mate", "T02", "b.py")
    assert subjects(clone)[0].startswith("T02: ")


def test_an_edit_while_another_ticket_runs_stays(
    planned_project: Path | None,
    repo: Path,
    projects_dir: Path,
    registry: RunRegistry,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
) -> None:
    def edit(_policy: AgentPolicy) -> None:
        ticket = load_ticket("hello", "T02", projects_dir=projects_dir)
        meta = ticket.meta.model_copy(update={"title": "Wave"})
        edit_ticket("hello", "T02", meta, ticket.body, projects_dir=projects_dir)

    loop, _ = make_loop(
        Hooked(FakeRunner([transcripts.implement()]), edit),
        [transcripts.review("approve", (True, True))],
        integrator=Delivery(clock=clock),
    )
    loop.start("hello", ticket_id="T01")
    loop.wait("hello", 30)
    latest = registry.get("hello").run_log.list_runs()[0]
    assert latest.status is RunStatus.DONE, latest.reason
    merged, edited, *_ = subjects(repo)
    assert merged.startswith("T01: ") and edited == "docs: edit T02"
    assert load_ticket("hello", "T02", projects_dir=projects_dir).meta.title == "Wave"
    # The repository says that T01 is done, and nothing is left to say on this machine.
    state = json.loads((projects_dir / "hello/.spoolhq/ticket-state.json").read_text("utf-8"))
    assert state == {"tickets": {}}
    listed = list_tickets("hello", projects_dir=projects_dir).tickets
    assert {t.id: t.meta.status for t in listed} == {"T01": "done", "T02": "ready"}
