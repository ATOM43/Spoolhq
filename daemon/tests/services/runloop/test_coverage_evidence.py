"""The coverage report as the reviewer's evidence, through whole runs (T113): only one this
gate run wrote is offered, and deleting an old one touches nothing git tracks and nothing
outside the worktree."""

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.gates import GateRun, run_gates
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import LocalIntegrator, machine
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.quality import _coverage, clear_report, offered_report
from spoolhq.services.runs import RunLog, RunRegistry, RunStatus
from tests.conftest import commit_file, fake_tool_cmd, run_git
from tests.services.runloop.conftest import Hooked, LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_notes_files import outcome, run
from tests.services.runloop.test_quality import MISSING, PASSED_TEST, coverage_ctx, gates_json, mark

pytestmark = pytest.mark.integration

REPORT = "backend/coverage.xml"
OFFERED = f"`{REPORT}` was written by the test gate for this commit"
WRITES = fake_tool_cmd("report", "rate.xml", REPORT)
WRITES_AND_FAILS = fake_tool_cmd("report", "rate.xml", REPORT, "1")
WRITES_NONE = fake_tool_cmd("pass")


def xml(rate: str) -> str:
    return f'<?xml version="1.0" ?>\n<coverage line-rate="{rate}">\n'


WORK = {"backend/app.py": "x = 1\n", "rate.xml": xml("0.998")}


def configure(projects_dir: Path, test: str, report: str | None = REPORT) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.lint, settings.commands.test = WRITES_NONE, test
    settings.gates.coverage_report = report
    save_project(settings, projects_dir=projects_dir)


@pytest.fixture(autouse=True)
def coverage_ticket(project: Path, repo: Path) -> None:
    """T01's only item states a coverage figure, and the repo ignores the report."""
    ticket = project / "tickets" / "T01-say-hello.md"
    text = ticket.read_text(encoding="utf-8").split("## Done when\n")[0]
    item = "## Done when\n- [ ] Coverage for app/services is above 90 %\n"
    ticket.write_text(text + item, encoding="utf-8")
    commit_file(repo, ".gitignore", "coverage.xml\n", "ignore the report")


@pytest.fixture
def symlinks(tmp_path: Path) -> None:
    """Skips here: a skip in the run's own thread wouldn't count."""
    try:
        (tmp_path / "probe").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")


class Seen:
    """What the reviewer finds at the report's path when it starts."""

    def __init__(self) -> None:
        self.reports: list[str | None] = []

    def __call__(self, policy: AgentPolicy) -> None:
        path = policy.worktree / REPORT
        self.reports.append(path.read_text(encoding="utf-8") if path.is_file() else None)


Reviewed = Callable[..., tuple[str, str | None]]


@pytest.fixture
def reviewed(make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock) -> Reviewed:
    """Run T01 with the real gates; the reviewer's prompt and the report it finds."""

    def go(
        cites: str,
        *,
        files: dict[str, str] | None = None,
        plant: Callable[[AgentPolicy], None] = lambda _policy: None,
    ) -> tuple[str, str | None]:
        seen, reviewer = Seen(), FakeRunner([transcripts.review("approve", (True,), file=cites)])
        implementer = FakeRunner([transcripts.implement({**WORK, **(files or {})})])
        loop, _ = make_loop(
            Hooked(implementer, plant),
            Hooked(reviewer, seen),
            integrator=LocalIntegrator(clock=clock),
        )
        loop.gates = run_gates
        run(loop)
        return reviewer.calls[0][0], seen.reports[0]

    return go


def excerpt(registry: RunRegistry, name: str) -> str:
    results = cast(list[dict[str, str]], gates_json(registry)["results"])
    return next(r["excerpt"] for r in results if r["name"] == name)


def test_a_coverage_item_is_met_on_the_report_and_the_ticket_merges(
    reviewed: Reviewed, registry: RunRegistry, projects_dir: Path
) -> None:
    configure(projects_dir, WRITES)
    prompt, found = reviewed(REPORT)
    assert OFFERED in prompt
    assert found == xml("0.998")
    assert outcome(registry) == (RunStatus.DONE, None, [("initial", "approved")])


def test_a_planted_report_is_deleted_and_not_offered(
    reviewed: Reviewed, registry: RunRegistry, projects_dir: Path
) -> None:
    configure(projects_dir, WRITES_NONE)
    prompt, found = reviewed(REPORT, files={REPORT: xml("1.0")})
    assert OFFERED not in prompt
    assert found is None
    missing = f"Coverage not compared: {REPORT} is missing or unreadable"
    assert excerpt(registry, "test_guard") == missing
    status, reason, _ = outcome(registry)
    assert status is RunStatus.BLOCKED
    assert f"{REPORT} is not in the change" in (reason or "")


def test_a_report_git_tracks_is_neither_deleted_nor_offered(
    reviewed: Reviewed, registry: RunRegistry, projects_dir: Path, repo: Path
) -> None:
    (repo / REPORT).parent.mkdir()
    (repo / REPORT).write_text(xml("0.5"), encoding="utf-8", newline="\n")
    run_git(repo, "add", "--force", REPORT)
    run_git(repo, "commit", "--quiet", "-m", "a tracked report")
    configure(projects_dir, WRITES_NONE)
    prompt, found = reviewed("backend/app.py")
    assert OFFERED not in prompt
    assert found == xml("0.5")
    assert outcome(registry)[0] is RunStatus.DONE
    assert run_git(repo, "status", "--porcelain") == ""
    assert (repo / REPORT).read_text(encoding="utf-8") == xml("0.5")
    assert REPORT not in run_git(repo, "show", "--name-only", "--format=", "main").split()


@pytest.mark.usefixtures("symlinks")
def test_a_symlinked_report_is_removed_and_its_target_untouched(
    reviewed: Reviewed, projects_dir: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.xml"
    outside.write_text("theirs", encoding="utf-8")

    def plant(policy: AgentPolicy) -> None:
        (policy.worktree / "backend").mkdir()
        (policy.worktree / REPORT).symlink_to(outside)

    configure(projects_dir, WRITES)
    prompt, found = reviewed(REPORT, plant=plant)
    assert outside.read_text(encoding="utf-8") == "theirs"
    assert (OFFERED in prompt, found) == (True, xml("0.998"))


@pytest.mark.usefixtures("symlinks")
def test_nothing_is_deleted_through_a_symlinked_folder_outside(
    reviewed: Reviewed, projects_dir: Path, repo: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "coverage.xml").write_text(xml("1.0"), encoding="utf-8")
    commit_file(repo, ".gitignore", "coverage.xml\n/linked\n", "ignore the link")
    configure(projects_dir, WRITES_NONE, "linked/coverage.xml")

    def plant(policy: AgentPolicy) -> None:
        (policy.worktree / "linked").symlink_to(outside, target_is_directory=True)

    prompt, _ = reviewed("rate.xml", plant=plant)
    assert "written by the test gate" not in prompt
    assert (outside / "coverage.xml").read_text(encoding="utf-8") == xml("1.0")


def test_no_report_configured_deletes_nothing_and_offers_nothing(
    reviewed: Reviewed, projects_dir: Path
) -> None:
    configure(projects_dir, WRITES_NONE, None)
    prompt, found = reviewed("rate.xml", files={REPORT: "left"})
    assert "written by the test gate" not in prompt
    assert found == "left"


def test_a_report_from_a_failed_test_gate_is_not_offered(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure(projects_dir, WRITES_AND_FAILS)
    offered: list[str | None] = []
    real = machine.run_gates

    def spy(ctx: RunContext, *args: object) -> GateRun:
        gate_run = real(ctx, *args)  # type: ignore[arg-type]
        assert (ctx.worktree.path / REPORT).is_file()
        offered.append(ctx.coverage_report)
        return gate_run

    monkeypatch.setattr(machine, "run_gates", spy)
    loop, _ = make_loop([transcripts.implement(WORK)] * 2)
    loop.gates = run_gates
    run(loop)
    assert offered == [None, None]
    assert loop.agents.reviewer.calls == []  # type: ignore[attr-defined]


def test_the_integration_rerun_lands_the_new_reports_coverage(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
) -> None:
    configure(projects_dir, fake_tool_cmd("report", "main.xml", REPORT))
    commit_file(repo, "main.xml", xml("0.998"), "main's rate")
    reviewer = FakeRunner([transcripts.review("approve", (True,), file=REPORT)])
    loop, _ = make_loop(
        [transcripts.implement({"backend/app.py": "x = 1\n"})],
        Hooked(reviewer, lambda _p: commit_file(repo, "main.xml", xml("0.95"), "main moved")),
        integrator=LocalIntegrator(clock=clock),
    )
    loop.gates = run_gates
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    assert OFFERED in reviewer.calls[0][0]
    assert gates_json(registry)["coverage"] == 95.0
    assert mark(registry.get("demo").run_log) == 95.0


# --- clear_report ---------------------------------------------------------------------


@pytest.fixture
def log(registry: RunRegistry) -> RunLog:
    return registry.get("demo").run_log


def test_a_deleted_report_fails_the_coverage_check_once_there_is_a_floor(
    repo: Path, log: RunLog
) -> None:
    (repo / "coverage.xml").write_text(xml("1.0"), encoding="utf-8")
    ctx = coverage_ctx(repo, log, "coverage.xml", floor=85)
    assert clear_report(ctx)
    assert _coverage(ctx, PASSED_TEST).problem == MISSING


@pytest.mark.usefixtures("symlinks")
def test_a_tracked_report_under_another_name_is_kept(repo: Path, log: RunLog) -> None:
    (repo / "real").mkdir()
    commit_file(repo, "real/report.xml", "tracked", "a tracked report")
    (repo / "alias").symlink_to(repo / "real", target_is_directory=True)
    assert not clear_report(coverage_ctx(repo, log, "alias/report.xml"))
    assert not clear_report(coverage_ctx(repo, log, "real/REPORT.xml"))  # one file on macOS
    assert (repo / "real" / "report.xml").is_file()


def test_a_report_that_cannot_be_deleted_is_not_fresh(repo: Path, log: RunLog) -> None:
    (repo / "coverage.xml").mkdir()
    assert not clear_report(coverage_ctx(repo, log, "coverage.xml"))


def test_a_report_in_the_change_is_not_offered_apart_from_it() -> None:
    ctx = cast(RunContext, SimpleNamespace(coverage_report=REPORT))
    assert offered_report(ctx, ["backend/app.py"]) == REPORT
    assert offered_report(ctx, [REPORT]) is None
