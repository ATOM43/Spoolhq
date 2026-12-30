"""A plan on the machine stays byte for byte as it was before a plan could live in the
repository (T136): ``fixtures/plan_on_machine.json`` was recorded with the code before it."""

import json
import threading
from pathlib import Path

from spoolhq.services.agents import FakeRunner
from spoolhq.services.deletion import Folders, delete_project
from spoolhq.services.planner import approve_plan, generate_plan
from spoolhq.services.projects import init_project, load_project, save_project
from spoolhq.services.runs import RunRegistry
from spoolhq.services.scheduler import NewTicket, apply_transition, create_ticket, edit_ticket
from spoolhq.services.tickets import load_ticket, save_ticket
from tests.conftest import FIXTURES_DIR, fake_tool_cmd, plan_transcript
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_plan_beside import planned

RECORDED = FIXTURES_DIR / "plan_on_machine.json"
SPEC = "# Objective\r\nSay hello.\r\n\r\n## Requirements\n- Politely, “always”.\n"
BY_HAND = (
    "---\r\nid: T09\r\ntitle: 'By hand'   # mine\r\nphase: 2\r\ndepends_on: [T01]\r\n"
    "status: ready\r\nestimate_h: 1.5\r\n---\r\n\r\n## Done when\r\n- [ ] It says hello\r\n"
)


def plan_files(workspace: Path, repo: Path) -> dict[str, str]:
    """The plan's files; the repository's path, which differs per run, is ``REPO``."""
    paths = [workspace / "project.yaml", workspace / "CONTEXT.md"]
    paths += sorted((workspace / "tickets").iterdir())
    return {
        path.relative_to(workspace).as_posix(): path.read_bytes()
        .decode("utf-8")
        .replace(str(repo.resolve()), "REPO")
        for path in paths
    }


def test_a_plan_on_the_machine_is_written_as_before(
    repo: Path,
    projects_dir: Path,
    worktrees: Path,
    home: Path,
    tmp_path: Path,
    registry: RunRegistry,
    make_loop: LoopFactory,
    transcripts: Transcripts,
) -> None:
    seen: dict[str, dict[str, str]] = {}
    workspace = init_project(
        "hello", repo, projects_dir=projects_dir, commands={"test": "just test"}
    ).path
    seen["created"] = plan_files(workspace, repo)

    settings = workspace / "project.yaml"
    text = settings.read_text(encoding="utf-8").replace("limits:\n", "limits:  # mine\n")
    settings.write_text(text, encoding="utf-8", newline="\n")
    loaded = load_project("hello", projects_dir=projects_dir)
    loaded.commands.install = "INSTALL"
    loaded.context.ui_spec = False
    loaded.limits.gate_retries = 1
    save_project(loaded, projects_dir=projects_dir)
    (workspace / "CONTEXT.md").write_bytes(SPEC.encode())
    seen["set up"] = plan_files(workspace, repo)

    drafts = {"tickets": [planned("T01"), planned("T02", "T01")]}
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
    seen["planned"] = plan_files(workspace, repo)

    approve_plan("hello", projects_dir=projects_dir)
    (workspace / "tickets" / "T09-by-hand.md").write_bytes(BY_HAND.encode())
    added = NewTicket(title="Say goodbye", done_when="- [ ] It says goodbye", depends_on=["T09"])
    create_ticket("hello", added, projects_dir=projects_dir)
    second = load_ticket("hello", "T02", projects_dir=projects_dir)
    meta = second.meta.model_copy(update={"title": "Say it: twice", "review_required": True})
    edit_ticket("hello", "T02", meta, second.body + "More.\n", projects_dir=projects_dir)
    by_hand = load_ticket("hello", "T09", projects_dir=projects_dir)
    by_hand.meta.tracker_ref = "task-1"
    save_ticket("hello", by_hand, projects_dir=projects_dir)
    apply_transition("hello", "T10", "draft", projects_dir=projects_dir)
    seen["approved and edited"] = plan_files(workspace, repo)

    loaded = load_project("hello", projects_dir=projects_dir)
    loaded.commands.install = fake_tool_cmd("pass")
    save_project(loaded, projects_dir=projects_dir)
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("approve", (True, True))])
    loop.start("hello", "T01")
    loop.wait("hello", 30)
    loaded = load_project("hello", projects_dir=projects_dir)
    loaded.commands.install = "INSTALL"
    save_project(loaded, projects_dir=projects_dir)
    seen["ran"] = plan_files(workspace, repo)
    assert "status: done" in seen["ran"]["tickets/T01-planned-t01.md"]

    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))
    assert seen == recorded
    assert sorted(path.name for path in workspace.iterdir()) == [
        ".spoolhq",
        "CONTEXT.md",
        "project.yaml",
        "runs",
        "tickets",
    ]
    assert not (workspace / ".spoolhq" / "ticket-state.json").exists()

    folders = Folders(projects_dir=projects_dir, worktrees_dir=worktrees, home=home)
    close = registry.open(workspace).run_log.close
    assert delete_project("hello", folders, delete_repo=False, close=close).left == []
    assert not workspace.exists()
