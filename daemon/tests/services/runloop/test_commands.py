"""The agent's failed and genuinely denied commands (T98): recorded from the structured
events only, shown in the retry prompt, and the commands that need a network left out
when the sandbox has none."""

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import AgentPolicy, ClaudeStreamParser, CodexStreamParser
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import RunLoop, gitlink
from spoolhq.services.runloop.commands import agent_commands
from spoolhq.services.runloop.transcript import Recorder
from spoolhq.services.runs import Attempt, RunLog, RunRegistry
from tests.services.runloop.conftest import (
    INIT_TOOLS,
    PASSING,
    LoopFactory,
    Transcripts,
    _assistant,
    _init,
    _result,
    failing,
)

PROFILE_LINE = "secret-tool: Could not connect: Operation not permitted"


def run_once(loop: RunLoop) -> int:
    run = loop.start("demo", "next", None)
    loop.wait("demo")
    return run.id


def attempt_of(registry: RunRegistry) -> tuple[RunLog, Attempt]:
    log = registry.get("demo").run_log
    run = log.start_run("T01")
    return log, log.start_attempt(run.id, "initial")


def codex_command(item_id: str, command: str, output: str, exit_code: int) -> dict[str, Any]:
    status = "completed" if exit_code == 0 else "failed"
    item = {"id": item_id, "type": "command_execution", "command": command}
    done = {**item, "aggregated_output": output, "exit_code": exit_code, "status": status}
    return {"type": "item.completed", "item": done}


def test_codex_failures_from_the_dogfood_runs_are_failures_not_denials(
    registry: RunRegistry, tmp_path: Path
) -> None:
    # The recorded incident (T98): every output began with the profile's secret-tool line.
    log, attempt = attempt_of(registry)
    record = Recorder(log, attempt, "implementer")
    parser = CodexStreamParser(tmp_path, read_only=False)
    lines = [
        codex_command("c1", "just lint", f"{PROFILE_LINE}\nerror: recipe `lint` failed\n", 1),
        codex_command("c2", "just test", f"{PROFILE_LINE}\ntests/test_comparison_api.py .", 130),
        codex_command("c3", "ls", f"{PROFILE_LINE}\nREADME.md\n", 0),
    ]
    for line in lines:
        for event in parser.feed(line):
            record(event)

    commands = agent_commands(log, attempt)

    assert commands["denied"] == []
    assert [(f["command"], f["exit_code"]) for f in commands["failed"]] == [("just lint", 1)]
    assert commands["failed"][0]["output"].startswith(PROFILE_LINE)
    # The stalled test run the agent stopped with Ctrl-C didn't fail: it didn't finish (T75).
    assert [(i["command"], i["exit_code"]) for i in commands["interrupted"]] == [("just test", 130)]


def started(item_id: str, command: str) -> dict[str, Any]:
    item = {"id": item_id, "type": "command_execution", "command": command}
    return {"type": "item.started", "item": {**item, "status": "in_progress"}}


def record_codex(log: RunLog, attempt: Attempt, path: Path, *lines: dict[str, Any]) -> None:
    now = iter(float(n) for n in range(0, 1000, 25))  # SpoolHQ's clock: 25 s a tick
    parser = CodexStreamParser(path, read_only=False, clock=lambda: next(now))
    record = Recorder(log, attempt, "implementer")
    for line in lines:
        for event in parser.feed(line):
            record(event)


def test_a_command_ended_by_a_signal_is_interrupted_with_its_duration_not_failed(
    registry: RunRegistry, tmp_path: Path
) -> None:
    log, attempt = attempt_of(registry)
    record_codex(
        log,
        attempt,
        tmp_path,
        started("c1", "just test"),
        codex_command("c1", "just test", "tests/test_comparison_api.py .", 130),
        codex_command("c2", "just lint", "", 143),  # no start event: no duration
    )

    commands = agent_commands(log, attempt)

    assert commands["failed"] == []
    assert commands["interrupted"] == [
        {"command": "just test", "exit_code": 130, "duration_s": 25.0},
        {"command": "just lint", "exit_code": 143, "duration_s": None},
    ]


def test_interrupted_or_failed_is_decided_by_the_exit_code_never_the_output(
    registry: RunRegistry, tmp_path: Path
) -> None:
    # Output that reads like the opposite verdict changes nothing (T75, as T98).
    log, attempt = attempt_of(registry)
    record_codex(
        log,
        attempt,
        tmp_path,
        codex_command("c1", "just test", "KeyboardInterrupt\nInterrupted: killed", 1),
        codex_command("c2", "just lint", "64 passed in 1.41s", 130),
        codex_command("c3", "just smoke", "Terminated", 128),  # 128 is not a signal
    )

    commands = agent_commands(log, attempt)

    assert [f["command"] for f in commands["failed"]] == ["just test", "just smoke"]
    assert [i["command"] for i in commands["interrupted"]] == ["just lint"]
    assert "output" not in commands["interrupted"][0]


def test_a_later_finished_run_replaces_an_earlier_interrupted_one(
    registry: RunRegistry, tmp_path: Path
) -> None:
    log, attempt = attempt_of(registry)
    record_codex(
        log,
        attempt,
        tmp_path,
        codex_command("c1", "just test", "", 130),
        codex_command("c2", "just test", "1 failed", 1),
    )

    commands = agent_commands(log, attempt)

    assert [f["command"] for f in commands["failed"]] == ["just test"]
    assert commands["interrupted"] == []


def test_claude_codes_structured_refusal_is_a_denial_and_not_also_a_failure(
    registry: RunRegistry, tmp_path: Path
) -> None:
    log, attempt = attempt_of(registry)
    record = Recorder(log, attempt, "implementer")
    parser = ClaudeStreamParser(tmp_path, billing="subscription")
    curl = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "curl x"}}
    lint = {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "just lint"}}
    results = [
        {"type": "tool_result", "tool_use_id": "t1", "content": "denied", "is_error": True},
        {"type": "tool_result", "tool_use_id": "t2", "content": "Exit code 1", "is_error": True},
    ]
    # The field Claude Code reports a refusal in: the result's `permission_denials`.
    denial = {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "curl x"}}
    for message in [
        _init(INIT_TOOLS),
        _assistant([curl, lint], 10, "m1"),
        {"type": "user", "message": {"role": "user", "content": results}},
        _result("Done.", 10, permission_denials=[denial]),
    ]:
        for event in parser.feed(message):
            record(event)

    commands = agent_commands(log, attempt)

    assert commands["denied"] == ["curl x"]
    assert commands["failed"] == [
        {"command": "just lint", "exit_code": None, "output": "Exit code 1"}
    ]


def test_a_long_output_keeps_its_end_and_marks_the_cut(
    registry: RunRegistry, tmp_path: Path
) -> None:
    log, attempt = attempt_of(registry)
    record = Recorder(log, attempt, "implementer")
    parser = CodexStreamParser(tmp_path, read_only=False)
    output = "x" * 5_000 + "\nFAILED the last line"
    for event in parser.feed(codex_command("c1", "just test", output, 1)):
        record(event)

    [failed] = agent_commands(log, attempt)["failed"]

    assert failed["output"].startswith("[… 3,521 characters cut …]\n")
    assert failed["output"].endswith("FAILED the last line")
    assert len(failed["output"]) < 1_600


def implement_with_commands(transcripts: Transcripts) -> Path:
    """An implementer run whose `just lint` fails and whose `curl x` Claude Code refuses."""
    lint = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "just lint"}}
    curl = {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "curl x"}}
    write = {
        "type": "tool_use",
        "id": "w0",
        "name": "Write",
        "input": {"file_path": "hello.py", "content": "x = 1\n"},
    }
    results = [
        {"type": "tool_result", "tool_use_id": "t1", "content": "lint broke", "is_error": True},
        {"type": "tool_result", "tool_use_id": "w0", "content": "File created"},
    ]
    note = json.dumps({"progress": "Added hello.", "summary": "Hello added.", "decisions": []})
    return transcripts._write(
        [
            _init(INIT_TOOLS),
            _assistant([lint, curl, write], 1000, "m1"),
            {"type": "system", "subtype": "permission_denied", "tool_name": "Bash",
             "tool_use_id": "t2", "message": "not allowed"},
            {"type": "user", "message": {"role": "user", "content": results}},
            _result(f"Done.\n<run-note>{note}</run-note>", 1000),
        ]
    )  # fmt: skip


def test_the_attempt_records_its_commands_and_the_retry_prompt_lists_them(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    loop, _ = make_loop(
        [implement_with_commands(transcripts), transcripts.implement()],
        [transcripts.review("approve")],
        gates=[failing("lint"), PASSING],
    )

    run_id = run_once(loop)

    first = registry.get("demo").run_log.list_attempts(run_id)[0]
    assert first.commands == {
        "failed": [{"command": "just lint", "exit_code": None, "output": "lint broke"}],
        "interrupted": [],
        "denied": ["curl x"],
    }
    retry = loop.agents.implementer.calls[1][0]  # type: ignore[attr-defined]
    assert "Commands you ran that failed" in retry
    assert "`just lint` failed:" in retry
    assert "lint broke" in retry
    assert "These commands were refused" in retry and "`curl x`" in retry


class NetworkPolicy(AgentPolicy):
    """A sandbox whose commands may reach a network: only the setting differs."""

    @classmethod
    def for_worktree(cls, *args: Any, **kwargs: Any) -> AgentPolicy:
        policy = AgentPolicy.for_worktree(*args, **kwargs)
        return dataclasses.replace(policy, network_domains=("example.com",))


@pytest.mark.parametrize("network", [False, True])
def test_smoke_is_offered_only_when_the_sandbox_has_a_network(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    network: bool,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.smoke = "just smoke"
    settings.commands.start = "just start"
    save_project(settings, projects_dir=projects_dir)
    if network:
        monkeypatch.setattr(gitlink, "AgentPolicy", NetworkPolicy)
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("approve")])

    run_once(loop)

    prompt = loop.agents.implementer.calls[0][0]  # type: ignore[attr-defined]
    commands = prompt[prompt.index("## Commands") : prompt.index("## The ticket")]
    assert "just start" not in commands  # it never exits, network or not
    assert ("- smoke: just smoke" in commands) is network
    assert ("SpoolHQ runs the smoke check itself" in commands) is not network
