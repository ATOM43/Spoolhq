"""A repo with notes files of its own, through real merges: they keep their exact bytes and
SpoolHQ's notes live in ``docs/spoolhq`` (T112)."""

from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.notes import OWN, notes_problems
from spoolhq.services.runloop import LocalIntegrator
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import run_git
from tests.services.runloop.conftest import (
    LoopFactory,
    ManualClock,
    Transcripts,
    write_ticket,
)
from tests.services.runloop.test_notes_files import loop_prompts, merge_one, outcome, show
from tests.services.runloop.test_pull_requests import (  # noqa: F401 - fixtures
    BRANCH,
    FakeGitHub,
    bare,
    fake,
    start,
    token,
)

pytestmark = pytest.mark.integration

# Headings after its entries: the kind the old conversion refused.
PROSE = b"# Decisions\n\n1. **SQLite**: one file.\n\n## Later\n\nOWN-DECISION-51c7 stays.\n"
CRLF = b"# Our log\r\n\r\n- caf\xe9 opened\r\n"
PLURAL = [{"area": "api", "title": "Routes are plural", "text": "SPOOL-DECISION-51c7."}]
SENT_BACK = "The agent edited notes files: {}; put progress and decisions in the run note instead"


def commit_bytes(repo: Path, name: str, data: bytes) -> str:
    """Commit ``name`` with exactly ``data``; its blob id."""
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_bytes(data)
    run_git(repo, "add", "--", name)
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", f"own {name}")
    return blob(repo, name)


def blob(repo: Path, name: str) -> str:
    return run_git(repo, "rev-parse", f"main:{name}").strip()


def tracked(repo: Path, ref: str = "main") -> set[str]:
    return set(run_git(repo, "ls-tree", "-r", "--name-only", ref).split())


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("DECISIONS.md", PROSE),
        ("PROGRESS.md", CRLF),
        ("docs/decisions/0001-use-postgres.md", b"# 1. Use Postgres\n"),
    ],
)
def test_the_repos_own_file_keeps_its_blob(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    name: str,
    data: bytes,
) -> None:
    before = commit_bytes(repo, name, data)
    had = tracked(repo)
    merge_one(make_loop, transcripts, clock, transcripts.implement(decisions=PLURAL))
    assert outcome(registry)[:2] == (RunStatus.DONE, None)
    assert blob(repo, name) == before
    assert (repo / name).read_bytes() == data
    assert tracked(repo) - had == {
        "hello.py",
        "docs/spoolhq/PROGRESS.md",
        "docs/spoolhq/DECISIONS.md",
        "docs/spoolhq/progress/T01.md",
        "docs/spoolhq/decisions/api.md",
    }


def test_seven_merges_stay_in_the_folder_and_number_on(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    repo: Path,
    project: Path,
) -> None:
    before = commit_bytes(repo, "DECISIONS.md", PROSE)
    for n in range(4, 8):
        write_ticket(project, f"T{n:02d}")
    implementer = FakeRunner(
        [
            transcripts.implement({f"m{n}.py": f"x = {n}\n"}, decisions=PLURAL if n < 3 else ())
            for n in range(1, 8)
        ]
    )
    reviews = [transcripts.review("approve", file=f"m{n}.py") for n in range(1, 8)]
    loop, _ = make_loop(implementer, reviews, integrator=LocalIntegrator(clock=clock))
    loop.start("demo", "all")
    loop.wait("demo")

    assert show(repo, "docs/spoolhq/DECISIONS.md").decode("utf-8") == (
        "# Decisions\n\n"
        "001 · Routes are plural · docs/spoolhq/decisions/api.md\n"
        "002 · Routes are plural · docs/spoolhq/decisions/api.md\n"
    )
    assert show(repo, "docs/spoolhq/PROGRESS.md").count(b"\n### ") == 5
    notes = {name for name in tracked(repo) if name.startswith("docs/spoolhq/progress/")}
    assert notes == {f"docs/spoolhq/progress/T{n:02d}.md" for n in range(1, 8)}
    assert notes_problems(repo, OWN) == []
    assert blob(repo, "DECISIONS.md") == before
    assert not {"PROGRESS.md", "docs/progress", "docs/decisions"} & tracked(repo)

    # The second prompt: SpoolHQ's decision and the repo's own, each in its own block.
    first, second = implementer.calls[0][0], implementer.calls[1][0]
    spoolhqs = second.split("\n<decisions>\n")[1].split("\n</decisions>\n")[0]
    own = second.split("\n<repo_decisions>\n")[1].split("\n</repo_decisions>\n")[0]
    assert "SPOOL-DECISION-51c7" in spoolhqs and "OWN-DECISION" not in spoolhqs
    assert "OWN-DECISION-51c7" in own and "SPOOL-DECISION" not in own
    assert "\n<decisions>\n" not in first and "OWN-DECISION-51c7" in first


def test_a_pull_request_writes_to_the_same_home(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    repo: Path,
    fake: FakeGitHub,  # noqa: F811
    token: str,  # noqa: F811
) -> None:
    before = commit_bytes(repo, "DECISIONS.md", PROSE)
    run_git(repo, "push", "--quiet", str(fake.bare), "main")
    implementer = FakeRunner([transcripts.implement()])
    start(make_loop, implementer, [transcripts.review("approve")], fake, clock)
    names = tracked(fake.bare, BRANCH)
    assert "docs/spoolhq/progress/T01.md" in names and "PROGRESS.md" not in names
    assert run_git(fake.bare, "rev-parse", f"{BRANCH}:DECISIONS.md").strip() == before


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize("name", ["docs/spoolhq/x.md", "docs/spoolhq/PROGRESS.md"])
def test_the_agent_never_writes_in_spoolhqs_folder(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    own: bool,
    name: str,
) -> None:
    if own:
        commit_bytes(repo, "DECISIONS.md", PROSE)
    files = {name: "# Mine\n", "hello.py": "x = 1\n"}
    if not own:  # with the branch's own file it would be allowed: main decides, not the branch
        files["DECISIONS.md"] = "# Mine\n"
    refused = name if own else f"DECISIONS.md, {name}"
    loop = merge_one(
        make_loop, transcripts, clock, transcripts.implement(files), transcripts.implement()
    )
    assert outcome(registry)[0] is RunStatus.BLOCKED
    assert SENT_BACK.format(refused) in loop_prompts(loop)[1]
    assert name not in tracked(repo)


def test_a_ticket_may_edit_the_repos_own_notes(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    commit_bytes(repo, "DECISIONS.md", PROSE)
    edit = transcripts.implement({"DECISIONS.md": "# Decisions\n\n2. **UTC**: always.\n"})
    # The reviewer's only evidence is that file: it counts as the ticket's work.
    merge_one(make_loop, transcripts, clock, edit, file="DECISIONS.md")
    assert outcome(registry)[:2] == (RunStatus.DONE, None)
    assert show(repo, "DECISIONS.md") == b"# Decisions\n\n2. **UTC**: always.\n"
    assert "docs/spoolhq/progress/T01.md" in tracked(repo)


def test_a_linked_folder_blocks_the_merge_and_writes_nothing_outside(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    commit_bytes(repo, "DECISIONS.md", PROSE)
    (repo / "docs").mkdir()
    try:
        (repo / "docs/spoolhq").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")
    run_git(repo, "add", "docs/spoolhq")
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", "link")
    main = run_git(repo, "rev-parse", "main")
    merge_one(make_loop, transcripts, clock)
    status, reason, _ = outcome(registry)
    assert status is RunStatus.BLOCKED
    assert reason == (
        "The notes files don't match: docs/spoolhq/progress/T01.md points outside the repository"
    )
    assert list(outside.iterdir()) == []
    assert run_git(repo, "rev-parse", "main") == main
