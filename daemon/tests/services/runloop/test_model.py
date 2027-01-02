"""Agents.for_project: each role starts the backend ``project.yaml`` names for it."""

import itertools
import json
from collections.abc import Collection
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import keyring
import pytest
from claude_agent_sdk._internal.message_parser import parse_message

from spoolhq.services.agents import (
    AgentSdkRunner,
    ClaudeCliRunner,
    CodexCliRunner,
    FakeRunner,
    backends,
)
from spoolhq.services.git import CommitFiles
from spoolhq.services.notes import NotesHome
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import Agents, PlanJobs, RunLoop, model
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runs import AttemptKind, RunRegistry, RunStatus
from tests.conftest import (
    AGENT_FIXTURES,
    CODEX_FIXTURES,
    DASHBOARD_PLAN,
    REFUSED_PROBE,
    TEST_API_KEY,
    FakeBackend,
    commit_file,
    fake_claude_cmd,
    fake_codex_cmd,
    fake_sdk_cmd,
    run_git,
    sandbox_which,
)
from tests.services.runloop.conftest import PASSING, FakeGates, ManualClock, Merging, Transcripts


def set_roles(projects_dir: Path, **roles: str) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    current = settings.agents.model_dump(mode="json", exclude_unset=True)
    agents = type(settings.agents).model_validate({**current, **roles})
    save_project(settings.model_copy(update={"agents": agents}), projects_dir=projects_dir)


@pytest.mark.integration
def test_each_role_starts_its_own_backend(
    fake_backend: FakeBackend,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    worktrees: Path,
    home: Path,
    clock: ManualClock,
    tmp_path: Path,
) -> None:
    planner = fake_backend("fake-planner", FakeRunner(DASHBOARD_PLAN, name="fake-planner"))
    implementer = fake_backend(
        "fake-implementer", FakeRunner(transcripts.implement(), name="fake-implementer")
    )
    record = tmp_path / "record.json"
    reviewer = ClaudeCliRunner(
        claude_cmd=fake_claude_cmd(transcripts.review("approve"), record),
        platform="linux",
        which=sandbox_which,
        home=tmp_path / "user-home",
        model="claude-test-model",
    )
    fake_backend("claude-code-cli", reviewer)
    set_roles(
        projects_dir,
        default="fake-planner",
        implementer="fake-implementer",
        reviewer="claude-code-cli",
    )

    roles = Agents.for_project(load_project("demo", projects_dir=projects_dir).agents)
    assert (roles.planner, roles.implementer, roles.reviewer) == (planner, implementer, reviewer)

    loop = RunLoop(
        registry,
        projects_dir=projects_dir,
        worktrees_dir=worktrees,
        home=home,
        integrator=Merging(),
        clock=clock,
        gates=FakeGates([PASSING]),
        poll_s=3600,
    )
    try:
        run = loop.start("demo", "T01")
        loop.wait("demo")
    finally:
        loop.close()

    log = registry.get("demo").run_log
    assert log.get_run(run.id).status is RunStatus.DONE
    [attempt] = log.list_attempts(run.id)
    assert (attempt.kind, attempt.backend) == (AttemptKind.INITIAL, "fake-implementer")
    assert len(implementer.calls) == 1  # type: ignore[attr-defined]
    # The approving review came from the claude binary, with the reviewer's read-only tools.
    argv = json.loads(record.read_text(encoding="utf-8"))["argv"]
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
    assert planner.calls == []  # type: ignore[attr-defined]

    # The planner, through the daemon's plan jobs, uses agents.default here.
    (projects_dir / "demo" / "CONTEXT.md").write_text("# Spec\n\nA dashboard.\n", "utf-8")
    plans = PlanJobs(registry, projects_dir=projects_dir, home=home)
    plan_run = plans.start("demo")
    plans.wait("demo", 30)
    [plan_attempt] = log.list_attempts(plan_run.id)
    assert plan_attempt.backend == "fake-planner"
    assert planner.calls  # type: ignore[attr-defined]
    assert len(implementer.calls) == 1  # type: ignore[attr-defined]


def codex_review(path: Path) -> Path:
    """A Codex reviewer run approving the three Done-when items."""
    evidence = [{"file": "hello.txt", "location": "1"}]
    items = [
        {"index": i, "result": "met", "evidence": evidence, "reason": f"item {i} ok"}
        for i in (1, 2, 3)
    ]
    review = json.dumps({"items": items, "scope_findings": []})
    lines = [
        {"type": "thread.started", "thread_id": "review"},
        {"type": "turn.started"},
        {
            "type": "item.completed",
            "item": {
                "id": "r1",
                "type": "agent_message",
                "text": f"Reviewed.\n<review>{review}</review>",
            },
        },
        {"type": "turn.completed", "usage": {"input_tokens": 500, "output_tokens": 100}},
    ]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


@pytest.mark.integration
def test_a_ticket_runs_end_to_end_on_codex(
    monkeypatch: pytest.MonkeyPatch,
    registry: RunRegistry,
    projects_dir: Path,
    worktrees: Path,
    home: Path,
    clock: ManualClock,
    tmp_path: Path,
) -> None:
    def codex(scenario: Path, record: str, *options: str) -> CodexCliRunner:
        return CodexCliRunner(
            codex_cmd=fake_codex_cmd(scenario, tmp_path / record, *options),
            platform="linux",
            which=sandbox_which,
            home=tmp_path / "user-home",
            system_config=tmp_path / "no-system-config.toml",
            allow_temp_worktree=True,  # pytest's tmp_path is a temp folder
            model="codex-test-model",
            egress_probe=REFUSED_PROBE,
        )

    implementer = codex(
        CODEX_FIXTURES / "success_writes_file.jsonl", "impl.json", "--write", "hello.txt"
    )
    reviewer = codex(codex_review(tmp_path / "review.jsonl"), "review.json")
    # Agents.for_project builds the implementer, the reviewer, then the planner.
    roles = itertools.cycle([implementer, reviewer, implementer])
    monkeypatch.setitem(backends.BACKENDS, "codex-cli", lambda base_url, model, effort: next(roles))
    set_roles(projects_dir, default="codex-cli")

    loop = RunLoop(
        registry,
        projects_dir=projects_dir,
        worktrees_dir=worktrees,
        home=home,
        integrator=(merging := Merging()),
        clock=clock,
        gates=FakeGates([PASSING]),
        poll_s=3600,
    )
    try:
        run = loop.start("demo", "T01")
        loop.wait("demo")
    finally:
        loop.close()

    log = registry.get("demo").run_log
    assert log.get_run(run.id).status is RunStatus.DONE
    [attempt] = log.list_attempts(run.id)
    assert (attempt.kind, attempt.backend) == (AttemptKind.INITIAL, "codex-cli")
    assert merging.calls == ["T01"]
    impl = json.loads((tmp_path / "impl.json").read_text(encoding="utf-8"))
    review = json.loads((tmp_path / "review.json").read_text(encoding="utf-8"))
    assert 'extends=":workspace"' in " ".join(impl["argv"])
    assert 'extends=":workspace"' not in " ".join(review["argv"])  # read-only reviewer
    assert "T01" in impl["stdin"]


def test_the_shared_transcripts_parse_as_the_agent_sdk_reads_them(transcripts: Transcripts) -> None:
    """Regression: the reviewer transcript's assistant line had no ``model``. The SDK's
    reader task forwards lines while ``query()`` parses them, so its parse error raced
    the ``result`` line: under load the run sometimes ended without a result."""
    paths = [transcripts.implement({"hello.txt": "hi"}), transcripts.review("approve")]
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            parse_message(json.loads(line))  # raises MessageParseError on a missing field


@pytest.mark.integration
def test_a_ticket_runs_end_to_end_on_the_agent_sdk(
    monkeypatch: pytest.MonkeyPatch,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    worktrees: Path,
    home: Path,
    clock: ManualClock,
    tmp_path: Path,
) -> None:
    """The shared ticket fixture through the run loop, both roles on the Agent SDK backend
    (the real SDK client, the fake CLI writing ``hello.txt`` when the hook allows it)."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    keyring.set_password("spoolhq", "anthropic", TEST_API_KEY)

    def sdk(scenario: Path, record: str) -> AgentSdkRunner:
        return AgentSdkRunner(
            cli_cmd=fake_sdk_cmd(scenario, tmp_path / record),
            platform="linux",
            which=sandbox_which,
            home=tmp_path / "user-home",
            model="claude-test-model",
        )

    implementer = sdk(AGENT_FIXTURES / "success_writes_file.jsonl", "impl.json")
    reviewer = sdk(transcripts.review("approve", file="hello.txt"), "review.json")
    # Agents.for_project builds the implementer, the reviewer, then the planner.
    roles = itertools.cycle([implementer, reviewer, implementer])
    monkeypatch.setitem(
        backends.BACKENDS, "claude-agent-sdk", lambda base_url, model, effort: next(roles)
    )
    set_roles(projects_dir, default="claude-agent-sdk")

    loop = RunLoop(
        registry,
        projects_dir=projects_dir,
        worktrees_dir=worktrees,
        home=home,
        integrator=(merging := Merging()),
        clock=clock,
        gates=FakeGates([PASSING]),
        poll_s=3600,
    )
    try:
        run = loop.start("demo", "T01")
        loop.wait("demo")
    finally:
        loop.close()

    log = registry.get("demo").run_log
    assert log.get_run(run.id).status is RunStatus.DONE
    [attempt] = log.list_attempts(run.id)
    assert (attempt.kind, attempt.backend) == (AttemptKind.INITIAL, "claude-agent-sdk")
    assert merging.calls == ["T01"]
    impl = json.loads((tmp_path / "impl.json").read_text(encoding="utf-8"))
    review = json.loads((tmp_path / "review.json").read_text(encoding="utf-8"))
    assert [hook["tool"] for hook in impl["hooks"]] == ["Write"]
    assert review["argv"][review["argv"].index("--tools") + 1] == "Read,Glob,Grep"
    assert "T01" in impl["stdin"]


def test_the_notes_home_is_asked_once_per_commit(
    git_repo: Path, git_identity: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every guard and prompt of an attempt asks, at six git calls each."""
    asked: list[str] = []

    class Counted(CommitFiles):
        def names(self, folder: str) -> Collection[str]:
            asked.append(self.commit)
            return super().names(folder)

    monkeypatch.setattr(model, "CommitFiles", Counted)

    def home_at(commit: str) -> NotesHome:
        ctx: Any = SimpleNamespace(worktree=SimpleNamespace(path=git_repo, base_sha=commit))
        get = RunContext.notes_home.fget
        assert get is not None
        return get(ctx)

    first = run_git(git_repo, "rev-parse", "HEAD").strip()
    assert [home_at(first).own for _ in range(3)] == [False] * 3
    calls = len(asked)
    assert calls and set(asked) == {first}
    second = commit_file(git_repo, "DECISIONS.md", "# Ours\n\n- one\n", "our own notes")
    assert [home_at(second).own, home_at(first).own] == [True, False]
    assert set(asked[calls:]) == {second}
