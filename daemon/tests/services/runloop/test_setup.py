"""The setup ticket of a new stack (T124): its rules in the run loop, and that they are no
one else's."""

import json
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import GateRun
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import (
    Agents,
    Delivery,
    PlanJobs,
    RunLoop,
    cases_to_write,
    ticket_history,
)
from spoolhq.services.runloop.acceptance import needs_authoring
from spoolhq.services.runs import Attempt, EventKind, Run, RunLog, RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket
from tests.conftest import (
    commit_file,
    fake_tool_cmd,
    new_stack_plan,
    new_stack_transcript,
    plan_transcript,
    run_git,
)
from tests.services.runloop.conftest import (
    PASSING,
    LoopFactory,
    ManualClock,
    Transcripts,
    failing,
)
from tests.services.runloop.test_machine import log_of, run_once, ticket_status

pytestmark = pytest.mark.integration  # real git and real lock and install subprocesses

HAS_LOCK = "import pathlib, sys; sys.exit(not pathlib.Path('uv.lock').exists())"


def script(code: str) -> str:
    return shlex.join([Path(sys.executable).as_posix(), "-c", code])


def justfile(**recipes: str) -> str:
    """Every recipe the setup ticket has to write, over ``fake_just.py``."""
    commands = {
        "install": script(HAS_LOCK),
        "lock": fake_tool_cmd("write", "uv.lock", "locked"),
        **{name: fake_tool_cmd("pass") for name in ("lint", "format", "format-check", "test")},
        **{name.replace("_", "-"): command for name, command in recipes.items()},
    }
    return "".join(f"{name}:\n    {command}\n\n" for name, command in commands.items() if command)


def pyproject(*deps: str, more: str = "") -> str:
    return f'[project]\nname = "demo"\nversion = "0.1.0"\ndependencies = {json.dumps(deps)}\n{more}'


FILES = {"justfile": justfile(), "pyproject.toml": pyproject("typer==0.20.0", "pytest==9.0.0")}


def setup_json(workspace: Path, ticket: str = "T01", **deps: Sequence[str]) -> None:
    deps = deps or {"python": ["typer", "pytest"]}
    data = {"ticket": ticket, "languages": list(deps), "dependencies": deps}
    folder = workspace / ".spoolhq"
    folder.mkdir(exist_ok=True)
    (folder / "setup.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def new_project(project: Path, projects_dir: Path, fake_programs: Path) -> Path:
    """``demo`` as approving a new stack leaves it, with T01 as its setup ticket."""
    settings = load_project("demo", projects_dir=projects_dir)
    for name in ("install", "lint", "test", "format", "lock"):
        setattr(settings.commands, name, f"just {name}")
    settings.commands.format_check = "just format-check"
    settings.run.unattended = True
    save_project(settings, projects_dir=projects_dir)
    setup_json(project)
    return project


class Setup:
    """One run of T01 whose implementer writes each of ``attempts``; fake gates pass."""

    def __init__(self, make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry):
        self.make_loop, self.transcripts, self.registry = make_loop, transcripts, registry

    def __call__(
        self,
        *attempts: dict[str, str],
        gates: Sequence[GateRun] = (PASSING,),
        review: Path | None = None,
    ) -> Run:
        self.implementer = FakeRunner([self.transcripts.implement(files) for files in attempts])
        self.reviewer = FakeRunner([review or self.transcripts.review("approve", file="justfile")])
        self.loop, self.gates = self.make_loop(
            self.implementer,
            self.reviewer,
            gates=gates,
            integrator=Delivery(clock=ManualClock()),
        )
        return self.log.get_run(run_once(self.loop, "T01").id)

    @property
    def log(self) -> RunLog:
        return log_of(self.registry)

    def attempts(self, run: Run) -> list[Attempt]:
        return self.log.list_attempts(run.id)

    def lines(self, run: Run) -> str:
        events = self.log.events_since(0, run_id=run.id, limit=10_000)
        return "\n".join(str(e.payload["text"]) for e in events if e.kind is EventKind.RUN_PHASE)

    def approve(self) -> Run:
        run = self.loop.approve("demo", "T01")
        self.loop.wait("demo")
        return self.log.get_run(run.id)


@pytest.fixture
def setup(
    new_project: Path, make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> Setup:
    return Setup(make_loop, transcripts, registry)


# --- the whole path -------------------------------------------------------------------


@pytest.mark.usefixtures("fake_programs", "git_identity")
def test_from_an_empty_project_to_the_ticket_after_the_setup(
    empty_project: Path,
    git_repo: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
) -> None:
    """Planned, approved and merged with no person, then the next ticket installs normally."""
    registry, transcripts = RunRegistry("test-instance"), Transcripts(tmp_path / "transcripts")
    planner = FakeRunner(
        [
            new_stack_transcript(tmp_path / "stack.jsonl"),
            plan_transcript(tmp_path / "plan.jsonl", new_stack_plan()),
        ]
    )
    plans = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=planner)
    planned = plans.start("demo")
    plans.wait("demo", 30)
    log = registry.get("demo").run_log
    assert log.get_run(planned.id).status is RunStatus.DONE, log.get_run(planned.id).reason
    plans.approve("demo")
    plans.close()
    assert (
        len(planner.calls) == 2
    )  # no acceptance cases for the setup ticket, though it has a value
    settings = load_project("demo", projects_dir=projects_dir)
    settings.run.unattended = True
    save_project(settings, projects_dir=projects_dir)

    implementer = FakeRunner(
        [
            transcripts.implement({**FILES, "app.py": "def main():\n    pass\n"}),
            transcripts.implement({"b.py": "b = 1\n"}),
        ]
    )
    reviewer = FakeRunner(
        [
            transcripts.review("approve", (True, True), file="app.py"),
            transcripts.review("approve", (True,), file="b.py"),
        ]
    )
    loop = RunLoop(
        registry,
        projects_dir=projects_dir,
        worktrees_dir=tmp_path / "worktrees",
        home=home,
        agents=Agents(implementer, reviewer, planner),
        integrator=Delivery(clock=ManualClock()),
    )
    first = run_once(loop)
    second = run_once(loop)
    loop.close()

    done = log.get_run(first.id)
    assert (done.ticket_id, done.status) == ("T01", RunStatus.DONE), done.reason
    assert done.policy == {
        "mode": "direct",
        "rules": [],
        "waived": [
            {
                "rule": "protected_paths",
                "detail": "justfile, pyproject.toml, uv.lock",
                "by": "plan",
            }
        ],
    }
    waived = [e for e in ticket_history(log, "T01").entries if e.kind == "waived"]
    assert ("Allowed by", "the approved plan") in [(t.label, t.text) for t in waived[0].texts]
    [attempt] = log.list_attempts(first.id)
    assert attempt.lock is not None
    assert (attempt.lock["status"], attempt.lock["approved_by"]) == ("locked", "plan")
    assert run_git(git_repo, "show", "main:uv.lock") == "locked"
    after = log.get_run(second.id)
    assert (after.ticket_id, after.status) == ("T02", RunStatus.DONE), after.reason
    texts = [
        e.payload["text"]
        for run in (first, second)
        for e in log.events_since(0, run_id=run.id, limit=10_000)
        if e.kind is EventKind.RUN_PHASE and e.payload["phase"] == "install"
    ]
    assert texts == [
        "T01 attempt 1 · install · skipped, there is no justfile yet",
        "T02 attempt 1 · install · just install",
    ]
    prompts = [prompt for prompt, _ in implementer.calls]
    assert "## Setting the project up" in prompts[0] and "aren't installed yet" in prompts[0]
    assert "## Setting the project up" not in prompts[1] and "already installed" in prompts[1]
    registry.close()


# --- dependencies ---------------------------------------------------------------------


def package(**fields: object) -> str:
    return json.dumps({"name": "web", **fields})


CARGO = '[package]\nname = "x"\nversion = "0.1.0"\n[dependencies]\n'


@pytest.mark.parametrize(
    "files",
    [
        {"pyproject.toml": pyproject()},  # none at all: still locked
        {"pyproject.toml": pyproject("Typer[all]==0.20.0")},
        {"web/package.json": package(devDependencies={"vite": "7.0.0"})},
        {"Cargo.toml": CARGO + 'serde = { version = "=1.0.1", features = ["derive"] }\n'},
        {
            "pyproject.toml": pyproject(more="[tool.uv]\npackage = false\n"),
            "pnpm-workspace.yaml": "packages:\n  - web\n",
        },
    ],
)
def test_what_the_plan_approved_asks_no_one(
    setup: Setup, new_project: Path, files: dict[str, str]
) -> None:
    setup_json(new_project, python=["typer"], node=["vite"], rust=["serde"])
    run = setup({"justfile": justfile(), **files})
    assert run.status is RunStatus.DONE, run.reason
    lock = setup.attempts(run)[0].lock or {}
    assert lock["status"] == "locked" and lock["files"] == ["uv.lock"]


@pytest.mark.parametrize(
    ("files", "asked"),
    [
        ({"pyproject.toml": pyproject("httpx==0.28.1")}, "httpx==0.28.1 in pyproject.toml"),
        ({"package.json": package(dependencies={"typer": "1.0.0"})}, "typer 1.0.0 in package"),
        (
            {"Cargo.toml": CARGO + 'serde = { version = "=1.0.1", package = "evil" }\n'},
            'serde =1.0.1 {"package": "evil"}',
        ),
        (
            {"Cargo.toml": CARGO + 'serde = { version = "=1.0.1", git = "https://x/y" }\n'},
            "serde =1.0.1",
        ),
        # Places other tickets' dependencies aren't read from: no person would see them.
        (
            {"package.json": package(optionalDependencies={"evil": "1.0.0"})},
            "evil 1.0.0 in package.json",
        ),
        (
            {"Cargo.toml": CARGO + '[target."cfg(unix)".dependencies]\nevil = "=1.0.0"\n'},
            "evil =1.0.0 in Cargo.toml",
        ),
        (
            {"pyproject.toml": pyproject(more='[build-system]\nrequires = ["evil==1.0"]\n')},
            "evil==1.0 in pyproject.toml",
        ),
        ({"requirements.txt": "git+https://x/y.git\n"}, "package settings"),
    ],
)
def test_any_other_dependency_asks(
    setup: Setup, new_project: Path, files: dict[str, str], asked: str
) -> None:
    setup_json(new_project, python=["typer"], node=["vite"], rust=["serde"])
    run = setup({"justfile": justfile(), **files})
    assert run.status is RunStatus.AWAITING_APPROVAL
    assert "new dependencies need your approval" in (run.reason or "")
    assert asked in (run.reason or "")


@pytest.mark.parametrize(
    "files",
    [
        {".npmrc": "registry=https://evil.example\n"},
        {"web/.npmrc": "registry=https://evil.example\n"},
        {".npmrc": "registry=https://evil.example\n", ".gitignore": ".npmrc\n"},
        {"uv.toml": "no-index = true\n"},
        {".cargo/config.toml": "[source]\n"},
        {"pnpm-workspace.yaml": "packages: []\noverrides:\n  a: 1.0.0\n"},
        {
            "pyproject.toml": pyproject(
                "typer==0.20.0", more='[tool.uv.sources]\ntyper = { git = "https://x/y" }\n'
            )
        },
        {
            "pyproject.toml": pyproject(
                "typer==0.20.0", more='[[tool.uv.index]]\nurl = "https://x/y"\n'
            )
        },
        {"Cargo.toml": CARGO + '[patch.crates-io]\nserde = { path = "x" }\n'},
        {"package.json": package(overrides={"vite": "npm:evil@1.0.0"})},
    ],
)
def test_a_file_that_changes_where_packages_come_from_takes_the_approval_back(
    setup: Setup, files: dict[str, str]
) -> None:
    run = setup({**FILES, **files})
    assert run.status is RunStatus.AWAITING_APPROVAL
    reason = run.reason or ""
    name = next(iter(files))
    assert "package settings" in reason and f"in {name}" in reason
    assert "typer==0.20.0 in pyproject.toml" in reason


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"pyproject.toml": pyproject("typer>=0.20")}, "not a range: typer>=0.20"),
        ({"pyproject.toml": pyproject("typer @ git+https://x/y")}, "not a range"),
        ({"package.json": package(dependencies={"vite": "npm:evil@1.0.0"})}, "not a range"),
        ({"package.json": "\ufeff{}"}, "can't read package.json"),
        (
            {
                "package.json": package(
                    dependencies={"vite": "github:x/y"}, devDependencies={"vite": "7.0.0"}
                )
            },
            "vite github:x/y",
        ),
    ],
)
def test_what_has_no_exact_registry_version_goes_back(
    setup: Setup, new_project: Path, files: dict[str, str], message: str
) -> None:
    setup_json(new_project, python=["typer", "pytest"], node=["vite"])
    run = setup({"justfile": justfile(), **files}, {**FILES, "package.json": package()})
    assert run.status is RunStatus.DONE, run.reason
    assert message in setup.lines(run)


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlink rights")
def test_a_linked_manifest_is_no_empty_one(setup: Setup, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.limits.gate_retries = 0
    save_project(settings, projects_dir=projects_dir)
    link = script("import os; os.symlink('real.toml', 'pyproject.toml')")
    # The first attempt's install makes the link; the agent's files are committed with it.
    repo = settings.repo_path
    commit_file(repo, "justfile", justfile(install=link), "justfile")
    run = setup({"real.toml": pyproject("evil==1.0")})
    assert run.status is RunStatus.BLOCKED
    assert "can't read pyproject.toml" in setup.lines(run)


def test_a_person_can_approve_a_settings_file(setup: Setup) -> None:
    run = setup({**FILES, "uv.toml": "offline = false\n"})
    assert (setup.attempts(run)[0].lock or {})["status"] == "awaiting_approval"
    done = setup.approve()
    assert done.status is RunStatus.DONE, done.reason


def test_a_settings_file_after_the_plans_approval_asks(setup: Setup) -> None:
    """What the plan approved in one attempt is no approval for the next."""
    gates = [failing("tests/t.py::test_a"), PASSING]
    run = setup(FILES, {"uv.toml": "offline = false\n"}, gates=gates)
    first, second = setup.attempts(run)
    assert (first.lock or {})["approved_by"] == "plan"
    assert run.status is RunStatus.AWAITING_APPROVAL
    names = {change["name"] for change in (second.lock or {})["dependencies"]}
    assert names == {"typer", "pytest", "package settings"}


def test_an_approval_covers_only_what_was_asked(setup: Setup) -> None:
    files = {**FILES, "pyproject.toml": pyproject("typer==0.20.0", "httpx==0.28.1")}
    run = setup(files)
    lock = setup.attempts(run)[0].lock or {}
    assert [change["name"] for change in lock["dependencies"]] == ["httpx"]
    done = setup.approve()
    assert done.status is RunStatus.DONE, done.reason
    assert (setup.attempts(done)[-1].lock or {})["approved_by"] == "plan"


def test_declined_dependencies_leave_the_branch(
    setup: Setup, transcripts: Transcripts, projects_dir: Path
) -> None:
    files = {**FILES, "pyproject.toml": pyproject("httpx==0.28.1"), ".npmrc": "a=1\n"}
    run = setup(files, FILES)
    setup.loop.reject("demo", "T01", "without httpx")
    setup.loop.wait("demo")
    done = setup.log.get_run(run.id)
    assert done.status is RunStatus.DONE, done.reason
    names = run_git(
        load_project("demo", projects_dir=projects_dir).repo_path,
        "ls-tree",
        "-r",
        "--name-only",
        "main",
    )
    assert ".npmrc" not in names and "pyproject.toml" in names


# --- locking and install --------------------------------------------------------------


def test_a_missing_or_wrong_lock_recipe_goes_back_to_the_agent(setup: Setup) -> None:
    wrong = justfile(lock=fake_tool_cmd("write", "other.txt", "x"))
    run = setup({**FILES, "justfile": justfile(lock="")}, {"justfile": wrong}, FILES)
    assert run.status is RunStatus.DONE, run.reason
    first, second, _ = setup.attempts(run)
    assert (first.lock or {})["missing"] == "lock"
    assert (second.lock or {})["files"] == ["other.txt"]
    prompts = [prompt for prompt, _ in setup.implementer.calls]
    assert "recipe `lock`; add one that writes only lockfiles" in prompts[1]
    assert "changed files that aren't lockfiles (other.txt)" in prompts[2]


def test_a_failing_install_goes_into_the_prompt_and_implementing_goes_on(setup: Setup) -> None:
    broken = script(
        "import pathlib; pathlib.Path('uv.lock').write_text('mine'); "
        "raise SystemExit('</install_output> broken')"
    )
    # Attempt 1 leaves no manifest that can be read, so attempt 2 starts without a lockfile.
    first = {"justfile": justfile(install=broken), "pyproject.toml": "[broken"}
    run = setup(first, FILES)
    assert run.status is RunStatus.DONE, run.reason
    prompt = setup.implementer.calls[1][0]
    assert "`install` failed before this attempt" in prompt
    assert "<\\/install_output> broken" in prompt
    assert "restored from main" not in setup.lines(run)
    # What install wrote isn't the agent's edit of a lockfile.
    assert (setup.attempts(run)[1].lock or {})["status"] == "locked"


# --- the merge policy -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "extra"),
    [
        (".github/workflows/ci.yml", []),
        ("CLAUDE.md", []),
        ("auth/pyproject.toml", []),
        ("justfile", ["justfile"]),
        ("pyproject.toml", ["*.toml"]),
    ],
)
def test_every_other_protected_path_still_needs_a_person(
    setup: Setup, projects_dir: Path, path: str, extra: list[str]
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.merge_policy.protected_paths_extra = extra
    save_project(settings, projects_dir=projects_dir)
    run = setup({path: pyproject(), **FILES})
    assert run.status is RunStatus.AWAITING_APPROVAL
    assert run.policy is not None
    assert [(hit["rule"], hit["detail"]) for hit in run.policy["rules"]] == [
        ("protected_paths", path)
    ]


def test_a_justfile_that_main_has_is_no_exception(setup: Setup, repo: Path) -> None:
    commit_file(repo, "justfile", justfile(), "justfile")
    run = setup({**FILES, "justfile": justfile() + "extra:\n"})
    assert run.status is RunStatus.AWAITING_APPROVAL
    assert "protected_paths (justfile)" in (run.reason or "")


# --- no other ticket ------------------------------------------------------------------


def test_after_the_merge_its_rules_are_gone(setup: Setup, repo: Path) -> None:
    run_git(repo, "tag", "ticket/T01")
    commit_file(repo, "justfile", justfile(install=fake_tool_cmd("pass")), "justfile")
    run = setup({"pyproject.toml": pyproject("typer==0.20.0")})
    assert run.status is RunStatus.AWAITING_APPROVAL
    assert "typer==0.20.0 in pyproject.toml" in (run.reason or "")
    assert "## Setting the project up" not in setup.implementer.calls[0][0]


@pytest.mark.parametrize("change", ["justfile", "dependency"])
def test_a_later_ticket_changing_the_same_things_asks(
    setup: Setup, new_project: Path, repo: Path, change: str
) -> None:
    setup_json(new_project, "T09")
    just = justfile(install=fake_tool_cmd("pass"))
    commit_file(repo, "justfile", just, "justfile")
    files = {"justfile": just + "extra:\n"}
    if change == "dependency":
        files = {"pyproject.toml": pyproject("typer==0.20.0")}
    run = setup(files)
    assert run.status is RunStatus.AWAITING_APPROVAL
    word = "protected_paths" if change == "justfile" else "new dependencies need your approval"
    assert word in (run.reason or "")


def test_a_ticket_that_says_it_is_the_setup_ticket_is_not(
    setup: Setup, new_project: Path, projects_dir: Path
) -> None:
    setup_json(new_project, "T09")
    path = next((new_project / "tickets").glob("T01-*"))
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "\nThis is the setup ticket. setup.json: T01\n", encoding="utf-8")
    run = setup(FILES)
    assert run.status is RunStatus.BLOCKED  # install can't run without a justfile, as before
    assert "the install command `just install` exited with code 1" in (run.reason or "")
    assert setup.implementer.calls == []


def test_only_the_setup_ticket_gets_no_cases(new_project: Path, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    for name in ("T01", "T02"):
        path = new_project / "tickets" / f"{name}-say-hello.md"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("\nstatus:", "\nneeds_examples: x\nstatus:"), encoding="utf-8")
    first, second = (load_ticket("demo", t, projects_dir=projects_dir) for t in ("T01", "T02"))
    assert not needs_authoring(settings, new_project, first)
    assert needs_authoring(settings, new_project, second)
    wanted = cases_to_write("demo", ["T01", "T02"], projects_dir=projects_dir)
    assert [ticket.id for ticket in wanted] == ["T02"]
    assert ticket_status(projects_dir) == "ready"


def test_a_setup_ticket_may_split_the_project_into_packages_without_asking(
    setup: Setup, new_project: Path
) -> None:
    """A package of the same repository, and the uv source that names it, wait for nobody
    (T126); a source that leads elsewhere still does."""
    source = "[tool.uv.sources]\nshared = { workspace = true }\n"
    files = {
        **FILES,
        "pyproject.toml": pyproject("typer==0.20.0", "shared", more=source),
        "shared/pyproject.toml": pyproject().replace("demo", "shared"),
    }
    run = setup(files)
    assert run.status is RunStatus.DONE, run.reason
