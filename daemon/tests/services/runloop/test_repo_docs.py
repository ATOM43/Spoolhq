"""A run's implementer prompt takes the repository's notes from the ticket's worktree, so
untracked, git-ignored or uncommitted text in the user's checkout never reaches it."""

from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.notes import END, START
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import commit_file
from tests.services.runloop.conftest import (
    PASSING,
    Hooked,
    LoopFactory,
    Transcripts,
    failing,
)

HELLO = {"hello.py": "def hello():\n    return 'hi'\n"}
HELLO_2 = {"hello.py": "def hello():\n    return 'hello'\n"}


@pytest.mark.integration
def test_a_git_ignored_claude_md_in_the_checkout_is_left_out(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, repo: Path
) -> None:
    commit_file(repo, ".gitignore", "CLAUDE.md\n", "ignore local notes")
    (repo / "CLAUDE.md").write_text("IGNORED-MARKER-9d1e: run graphify first\n", "utf-8")
    implementer = FakeRunner([transcripts.implement(HELLO)])
    loop, _ = make_loop(implementer, [transcripts.review("approve")])

    run = loop.start("demo", "next", "T01")
    loop.wait("demo")

    assert registry.get("demo").run_log.get_run(run.id).status is RunStatus.DONE
    [(prompt, _)] = implementer.calls
    assert "IGNORED-MARKER-9d1e" not in prompt
    assert "<claude_md>\n" not in prompt


@pytest.mark.integration
def test_the_committed_notes_win_over_the_checkout(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, repo: Path
) -> None:
    commit_file(repo, "CLAUDE.md", "COMMITTED-CLAUDE-4a1b\n", "claude")
    committed = f"# Progress\n\n{START}\n{END}\n\nCOMMITTED-PROGRESS-4a1b\n"
    commit_file(repo, "PROGRESS.md", committed, "progress")

    def edit_checkout(_: AgentPolicy) -> None:
        # The user edits the checkout while attempt 1 runs; attempt 2's prompt is built after.
        (repo / "CLAUDE.md").write_text("CHECKOUT-CLAUDE-8c2d\n", "utf-8")
        progress = "# Progress\n\n## P1\n\nCHECKOUT-PROGRESS-8c2d\n"
        (repo / "PROGRESS.md").write_text(progress, "utf-8")

    inner = FakeRunner([transcripts.implement(HELLO), transcripts.implement(HELLO_2)])
    loop, _ = make_loop(
        Hooked(inner, edit_checkout),
        [transcripts.review("approve")],
        gates=[failing("tests/t.py::test_a"), PASSING],
    )

    run = loop.start("demo", "next", "T01")
    loop.wait("demo")

    assert registry.get("demo").run_log.get_run(run.id).status is RunStatus.DONE
    assert len(inner.calls) == 2
    for prompt, _ in inner.calls:
        assert "COMMITTED-CLAUDE-4a1b" in prompt and "COMMITTED-PROGRESS-4a1b" in prompt
        assert "8c2d" not in prompt
