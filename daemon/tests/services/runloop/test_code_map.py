"""The code map through the run loop: built in the worktree before the first attempt,
updated only when the code changed, cached per project, never committed."""

import re
import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.codegraph import IsStopped, NoCodeMap, Say, Stopped, cache, tool
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import RunLoop, prompting
from spoolhq.services.runs import EventKind, Run, RunRegistry, RunStatus
from tests.conftest import FakeGraphify, run_git
from tests.services.runloop.conftest import (
    LINT_FAILING,
    PASSING,
    LoopFactory,
    Merging,
    Transcripts,
    failing,
)

HELLO = {"hello.py": "def hello():\n    return 'hi'\n"}


def run_once(loop: RunLoop, ticket: str) -> Run:
    run = loop.start("demo", "next", ticket)
    loop.wait("demo")
    return run


def status(registry: RunRegistry, run: Run) -> RunStatus:
    return registry.get("demo").run_log.get_run(run.id).status


def map_lines(registry: RunRegistry, run: Run) -> list[str]:
    events = registry.get("demo").run_log.events_since(0, run_id=run.id)
    phases = [e.payload for e in events if e.kind is EventKind.RUN_PHASE]
    return [str(p["text"]) for p in phases if p["phase"] == "code_map"]


def set_code_map_chars(projects_dir: Path, chars: int) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    context = settings.context.model_copy(update={"code_map_chars": chars})
    save_project(settings.model_copy(update={"context": context}), projects_dir=projects_dir)


@pytest.mark.integration
def test_the_implementer_and_the_reviewer_get_the_map(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    fake_graphify: FakeGraphify,
    project: Path,
    repo: Path,
    worktrees: Path,
) -> None:
    implementer = FakeRunner([transcripts.implement(HELLO)])
    reviewer = FakeRunner([transcripts.review("approve")])
    merging = Merging()
    loop, _ = make_loop(implementer, reviewer, integrator=merging)

    run = run_once(loop, "T01")

    assert status(registry, run) is RunStatus.DONE
    [(prompt, _)] = implementer.calls
    assert "\n## Code map\n" in prompt
    assert "### Community 0" in prompt
    for line in map_lines(registry, run):
        assert re.fullmatch(r"T01 · (mapping the code|mapped the code in \d+ s)", line)
    assert map_lines(registry, run)[-1].startswith("T01 · mapped")  # not at work any more
    [(review_prompt, _)] = reviewer.calls
    assert "\n<code_map>\n" in review_prompt
    assert "### Community 0" in review_prompt
    # Built from the run's worktree, into the workspace's cache, before the attempt.
    [build] = [call for call in fake_graphify.calls() if call["command"] == "full"]
    assert Path(build["argv"][1]) == worktrees / "demo" / "T01"
    assert (project / ".spoolhq" / "codegraph" / "current.json").is_file()
    # Nothing of the graph in the repository or the ticket's commits.
    assert not (repo / "graphify-out").exists()
    tracked = run_git(repo, "ls-files").splitlines() + run_git(repo, "status", "--short").split()
    assert not [path for path in tracked if "graphify" in path or "codegraph" in path]
    assert merging.commits["T01"] == ["spool: T01 attempt 1"]


@pytest.mark.integration
def test_the_next_run_updates_the_cache_instead_of_rebuilding(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    fake_graphify: FakeGraphify,
) -> None:
    implementer = FakeRunner([transcripts.implement(HELLO), transcripts.implement(HELLO)])
    reviewer = FakeRunner([transcripts.review("approve"), transcripts.review("approve")])
    loop, _ = make_loop(implementer, reviewer, gates=[PASSING, PASSING])

    first = run_once(loop, "T01")
    second = run_once(loop, "T02")

    assert status(registry, first) is status(registry, second) is RunStatus.DONE
    # Each review updates it too: the attempt's commit changed the code.
    assert fake_graphify.commands() == ["full", "cluster", *["update", "cluster"] * 3]
    assert all("## Code map" in prompt for prompt, _ in implementer.calls)


@pytest.mark.integration
def test_a_retry_updates_the_map_only_after_the_code_changed(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    fake_graphify: FakeGraphify,
) -> None:
    # Attempt 1 adds hello.py; attempt 2 writes the same file again (no change).
    implementer = FakeRunner([transcripts.implement(HELLO) for _ in range(3)])
    reviewer = FakeRunner([transcripts.review("approve")])
    loop, _ = make_loop(implementer, reviewer, gates=[failing("t::a"), LINT_FAILING, PASSING])

    run = run_once(loop, "T01")

    assert status(registry, run) is RunStatus.DONE
    assert len(implementer.calls) == 3
    # Before attempt 1: a full build; before 2: an update (hello.py was committed);
    # before 3: nothing, the code is as it was before attempt 2.
    assert fake_graphify.commands() == ["full", "cluster", "update", "cluster"]
    assert all("## Code map" in prompt for prompt, _ in implementer.calls)


@pytest.mark.integration
def test_without_graphify_the_run_carries_on_with_one_note(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
) -> None:
    implementer = FakeRunner([transcripts.implement(HELLO) for _ in range(2)])
    reviewer = FakeRunner([transcripts.review("approve")])
    loop, _ = make_loop(implementer, reviewer, gates=[failing("t::a"), PASSING])

    run = run_once(loop, "T01")

    assert status(registry, run) is RunStatus.DONE
    assert not any("## Code map" in prompt for prompt, _ in implementer.calls)
    # Once: not again before the retry or the review.
    assert map_lines(registry, run) == ["T01 · no code map on this system yet"]


@pytest.mark.integration
def test_a_hanging_graphify_does_not_hold_up_the_run(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    fake_graphify: FakeGraphify,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tool, "FULL_TIMEOUT_S", 1.0)
    fake_graphify.configure(sleep=60)
    implementer = FakeRunner([transcripts.implement(HELLO) for _ in range(2)])
    loop, _ = make_loop(implementer, [transcripts.review("approve")], gates=[failing("t"), PASSING])

    run = run_once(loop, "T01")

    assert status(registry, run) is RunStatus.DONE
    assert not any("## Code map" in prompt for prompt, _ in implementer.calls)
    assert fake_graphify.commands() == ["full"]  # timed out once, not tried again


@pytest.mark.integration
def test_zero_chars_turns_the_map_off(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    fake_graphify: FakeGraphify,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_code_map_chars(projects_dir, 0)
    monkeypatch.setattr(cache, "ready_program", None)  # so nothing is fetched either
    implementer = FakeRunner([transcripts.implement(HELLO)])
    loop, _ = make_loop(implementer, [transcripts.review("approve")])

    run = run_once(loop, "T01")

    assert status(registry, run) is RunStatus.DONE
    [(prompt, _)] = implementer.calls
    assert "## Code map" not in prompt
    assert fake_graphify.calls() == []


@pytest.mark.integration
@pytest.mark.parametrize("ask", ["cancel", "pause", "close"])
def test_a_stop_during_the_download_ends_the_step_without_a_note(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    monkeypatch: pytest.MonkeyPatch,
    ask: str,
) -> None:
    downloading = threading.Event()

    def ready_program(home: Path, say: Say, stopped: IsStopped) -> None:
        say("getting Graphify")
        downloading.set()
        while not stopped():
            threading.Event().wait(0.01)
        raise Stopped

    monkeypatch.setattr(cache, "ready_program", ready_program)
    implementer = FakeRunner([transcripts.implement(HELLO)])
    loop, _ = make_loop(implementer, [transcripts.review("approve")])
    run = loop.start("demo", "next", "T01")
    assert downloading.wait(30)

    loop.close() if ask == "close" else getattr(loop, ask)("demo")
    loop.wait("demo")

    ended = {"cancel": RunStatus.CANCELLED, "pause": RunStatus.PAUSED, "close": RunStatus.RUNNING}
    assert status(registry, run) is ended[ask]
    assert implementer.calls == []
    assert map_lines(registry, run) == ["T01 · getting Graphify"]


def test_the_reason_is_one_redacted_line(
    fake_graphify: FakeGraphify, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = "sk-ant-api03-" + "a" * 80

    def fail(*_: object, **__: object) -> None:
        raise NoCodeMap(f"graphify said:\n{key}\n" + "x" * 1000)

    monkeypatch.setattr(prompting, "refresh", fail)
    lines: list[str] = []
    assert prompting._map(tmp_path, tmp_path, tmp_path, lines.append, lambda: False) is None
    [line] = lines
    assert line.startswith("no code map: graphify said:")
    assert "\n" not in line
    assert key not in line
    assert len(line) <= prompting.NOTE_CHARS + 50
