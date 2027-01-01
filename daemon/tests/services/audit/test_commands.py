"""The project's own commands: what their results and their output say."""

from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.audit import KINDS, PARTS, Part, PartName, Stopped, commands, parts
from spoolhq.services.gates import SandboxError
from tests.conftest import fake_tool_cmd, run_git
from tests.repo_plan import snapshot
from tests.services.audit.conftest import AWS, World, found
from tests.services.gates.test_lint_output import RUFF

pytestmark = pytest.mark.integration
PASS = fake_tool_cmd("pass")
COMMANDS: tuple[PartName, ...] = ("install", "lint", "tests", "coverage")
GATES = Path(__file__).parent.parent / "gates"


def states(world: World, **more: Any) -> dict[str, str]:
    report = world.audit(**more)
    return {name: report.part(name).state for name in COMMANDS}


def test_all_pass(world: World) -> None:
    world.commit({"tests/test_a.py": "def test_a(): pass\n", "a.py": "a = 1\n"})
    world.commands(install=PASS, lint=PASS, test=PASS)
    report = world.audit()
    assert report.findings == []
    assert report.part("tests").numbers == {"passed": 1, "failing": 0}
    assert report.part("coverage").state == "not_measured"


def test_no_commands(world: World) -> None:
    report = world.audit()
    reasons = {name: report.part(name).reason for name in COMMANDS}
    assert reasons["install"] == "the project has no install command"
    assert reasons["lint"] == "the project has no lint command"
    assert reasons["tests"] == "no test ran"
    assert [item.text for item in report.findings] == [
        "The project has no test command",
        "There is no test file",
    ]


def test_unconfirmed_commands_never_run(world: World, tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    world.commit({"tests/test_a.py": "def test_a(): pass\n"})
    command = fake_tool_cmd("marker", marker.as_posix())
    world.commands(install=command, lint=command, test=command)
    report = world.audit(refused="not confirmed")
    assert [report.part(name).reason for name in COMMANDS[:3]] == ["not confirmed"] * 3
    assert {report.part(name).state for name in COMMANDS} == {"not_measured"}
    assert report.part("files").state == "measured"
    assert report.findings == [] and not marker.exists()


@pytest.mark.parametrize(
    ("command", "text"),
    [
        (fake_tool_cmd("lint-error"), "failed with exit code 1"),
        ("no-such-program-here install", "couldn't start"),
        (fake_tool_cmd("sleep"), "didn't end within 1 s"),
    ],
)
def test_an_install_that_does_not_pass(world: World, command: str, text: str) -> None:
    world.commit({"tests/test_a.py": "def test_a(): pass\n"})
    world.commands(install=command, lint=PASS, test=PASS)
    report = world.audit(limit_s=1 if "sleep" in command else 60)
    (item,) = report.findings
    assert item.kind == "install" and text in item.text
    assert report.part("install").numbers == {"passed": 0}
    for name in ("lint", "tests"):
        assert report.part(name).state == "not_measured"  # type: ignore[arg-type]
        assert report.part(name).reason == "the install command didn't pass"  # type: ignore[arg-type]


def test_lint_problems_per_file(world: World) -> None:
    """ESLint writes whole paths; a command in a subfolder writes them from there."""
    world.commit({"web/src/a.ts": "a\n", "web/src/b.ts": "b\n", "x/c.ts": "", "y/c.ts": ""})
    root = world.tmp_path / "wt" / "T00"
    eslint = (
        f"\n{root}/web/src/a.ts\n  1:7   error  'x' is never used  no-unused-vars\n"
        "  2:1  warning  Unexpected any  no-explicit-any\n\n✖ 2 problems\n"
        "src/b.ts:3:1: E1 bad\nc.ts:1:1: E1 which one\nnot/there.ts:1:1: E1 gone\n"
    )
    world.commands(lint=world.says(eslint))
    report = world.audit()
    assert [(i.file, i.number, i.text) for i in found(report, "lint")] == [
        ("web/src/a.ts", 2, "2 lint problems"),
        ("web/src/b.ts", 1, "1 lint problem"),
    ]
    assert report.part("lint").numbers == {"passed": 0, "problems": 3}


def test_ruff_and_output_that_names_no_file(world: World) -> None:
    world.commit({"src/app/a.py": "import os\n", "src/app/b.py": "b = 1\n"})
    world.commands(lint=world.says(RUFF))
    assert [i.file for i in found(world.audit(), "lint")] == ["src/app/a.py", "src/app/b.py"]
    world.commands(lint=world.says("something is wrong", 3))
    (item,) = found(world.audit(), "lint")
    assert item.file is None and item.text.endswith("failed with exit code 3 and names no file")


@pytest.mark.parametrize(
    ("output", "files", "expected"),
    [
        (
            "FAILED tests/test_math.py::test_add - assert 2 == 3\n"
            "FAILED tests/test_math.py::test_sub[a b] - x\n",
            ["tests/test_math.py"],
            {
                "tests/test_math.py::test_add": "tests/test_math.py",
                "tests/test_math.py::test_sub[a b]": "tests/test_math.py",
            },
        ),
        ((GATES / "vitest.log").read_text("utf-8"), [], None),
        ((GATES / "jest.log").read_text("utf-8"), [], None),
        ((GATES / "cargo_test.log").read_text("utf-8"), [], None),
    ],
    ids=["pytest", "vitest", "jest", "cargo"],
)
def test_each_failing_test(
    world: World, output: str, files: list[str], expected: dict[str, str] | None
) -> None:
    world.commit(dict.fromkeys(["tests/other_test.py", *files], "x\n"))
    world.commands(test=world.says(output))
    report = world.audit()
    tests = found(report, "test")
    assert tests and len({item.id for item in tests}) == len(tests)
    assert report.part("tests").numbers == {"passed": 0, "failing": len(tests)}
    if expected is not None:
        prefix = "The test fails: "
        assert {item.text.removeprefix(prefix): item.file for item in tests} == expected


def test_tests_that_fail_without_a_name_and_ones_that_hang(world: World) -> None:
    world.commit({"tests/test_a.py": "def test_a(): pass\n"})
    world.settings(lambda project: setattr(project.gates, "coverage_report", "coverage.xml"))
    world.commands(test=world.says("boom", 2))
    (item,) = world.audit().findings
    assert item.text.endswith("failed with exit code 2 and names no test")
    world.commands(test=fake_tool_cmd("sleep"))
    report = world.audit(limit_s=1)
    part = report.part("tests")
    assert part.state == "failed" and part.reason is not None
    assert part.reason.endswith("didn't end within 1 s") and report.findings == []
    assert report.part("coverage").reason == "the tests didn't pass"


@pytest.mark.parametrize(
    "path", ["src/lib.rs", "pkg/a_test.go", "spec/a_spec.rb", "web/a.test.ts", "app/test_a.py"]
)
def test_what_a_test_file_is(world: World, path: str) -> None:
    world.commit({path: "#[test]\nfn adds() {}\n"})
    assert [item.text for item in found(world.audit(), "no_tests")] == [
        "The project has no test command"
    ]


def test_the_coverage_is_a_number_and_only_of_this_run(world: World, tmp_path: Path) -> None:
    report = '<?xml version="1.0"?>\n<coverage line-rate="0.915"></coverage>\n'
    (tmp_path / "from.xml").write_text(report, encoding="utf-8")
    world.commit({"tests/test_a.py": "x\n", "coverage.xml": report})
    world.settings(lambda project: setattr(project.gates, "coverage_report", "coverage.xml"))
    world.commands(test=PASS)  # which writes none; the repository's own isn't taken
    part = world.audit().part("coverage")
    assert part.state == "failed" and part.reason is not None and "coverage.xml" in part.reason
    world.commands(test=fake_tool_cmd("report", (tmp_path / "from.xml").as_posix(), "coverage.xml"))
    part = world.audit().part("coverage")
    assert (part.state, part.numbers) == ("measured", {"percent": 91.5})


def test_a_secret_in_an_output_is_nowhere(world: World) -> None:
    world.commit({"tests/test_a.py": "x\n"})
    world.commands(
        lint=world.says(f'password = "{AWS}"'),
        test=world.says(f"FAILED tests/test_a.py::test_a[{AWS}] - {AWS}"),
    )
    report = world.audit()
    assert AWS not in report.model_dump_json() and len(found(report, "test")) == 1


def test_a_part_that_breaks_stops_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object, **__: object) -> Any:
        raise ValueError(AWS)

    def no_sandbox(*_: object, **__: object) -> Any:
        raise SandboxError("the gate sandbox can't start")

    world.commit({"a.py": "a = 1\n"})
    world.commands(install=PASS, lint=PASS)
    monkeypatch.setitem(parts.MEASURES, "secrets", broken)
    monkeypatch.setattr(commands, "run_gates", no_sandbox)
    report = world.audit()
    assert report.part("secrets").reason == "unexpected error (ValueError)"
    assert report.part("install").reason == "the gate sandbox can't start"
    assert [part.name for part in report.parts] == list(PARTS)
    assert AWS not in report.model_dump_json()


@pytest.mark.parametrize("stop_in", PARTS)
def test_cancelling_in_each_part(world: World, stop_in: PartName) -> None:
    world.commit({"a.py": "a = 1\n", "tests/test_a.py": "x\n"})
    world.commands(install=PASS, lint=PASS, test=PASS)
    told = []

    def on_part(name: PartName, part: Part | None) -> None:
        told.append(name)
        if name == stop_in:
            world.cancel.set()

    with pytest.raises(Stopped):
        world.audit(on_part=on_part)
    assert told[-1] == stop_in
    assert len(run_git(world.repo, "worktree", "list").splitlines()) == 1


def test_the_checkout_is_never_seen_or_changed(world: World, tmp_path: Path) -> None:
    world.commit({"a.py": "a = 1\n", ".gitignore": "ignored\n"})
    run_git(world.repo, "reset", "--quiet", "--hard")
    (world.repo / "a.py").write_text("x = 1\n" * 700, encoding="utf-8", newline="\n")
    (world.repo / "new.py").write_text(f'k = "{AWS}"\n', encoding="utf-8", newline="\n")
    (world.repo / "ignored").write_text("here\n", encoding="utf-8", newline="\n")
    world.commands(install=PASS, lint=fake_tool_cmd("marker", "made-by-lint"))

    def state() -> object:
        return (
            snapshot(world.repo),
            run_git(world.repo, "status", "--porcelain", "--ignored"),
            run_git(world.repo, "for-each-ref"),
            run_git(world.repo, "worktree", "list"),
            (world.repo / ".git" / "config").read_bytes(),
            (world.repo / ".git" / "index").read_bytes(),
        )

    before = state()
    report = world.audit()
    assert state() == before
    assert report.part("files").numbers["lines"] == 2
    assert {item.kind for item in report.findings} == {"no_tests"}


def test_every_kind_has_its_part() -> None:
    assert set(KINDS.values()) <= set(PARTS)
