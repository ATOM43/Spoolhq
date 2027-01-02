"""The bug proof on real small repositories: which files are put on the old code, what each end
of the two commands says, and that nothing else is touched (T146). Whole runs are in
``test_bug_proof_run.py``."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from spoolhq.services.gates import BugProof, GateStatus, SandboxError
from spoolhq.services.git import PROOF_WORKTREE, WorktreeManager, recover_worktrees
from spoolhq.services.projects import Commands, Project
from spoolhq.services.projects.model import GatesSettings
from spoolhq.services.runloop import bug_proof
from spoolhq.services.runloop.model import Flags, RunContext
from tests.conftest import UNSANDBOXED, commit_file, fake_tool_cmd, run_git

pytestmark = pytest.mark.integration

PY = Path(sys.executable).as_posix()
PYTEST = f"{PY} -m pytest -q -p no:cacheprovider"
OLD = {
    "desk.py": "def borrow(count):\n    return count < 5\n",
    "tests/test_desk.py": "import desk\n\n\ndef test_lends():\n    assert desk.borrow(1)\n",
}
FIX = {"desk.py": "def borrow(count):\n    return count <= 5\n"}
LIMIT = OLD["tests/test_desk.py"] + "\n\ndef test_limit():\n    assert desk.borrow(5)\n"
SHOWS = {**FIX, "tests/test_desk.py": LIMIT}
NOTHING = {**FIX, "tests/test_desk.py": LIMIT.replace("borrow(5)", "borrow(4)")}
FAILS = "1 test fails without the fix: tests/test_desk.py::test_limit"


class Bug:
    """A repository with a ticket's worktree, as the run loop has them."""

    def __init__(self, repo: Path, root: Path, workspace: Path) -> None:
        self.repo, self.root = repo, root
        self.manager = WorktreeManager(repo, "demo", "main", root)
        self.attempts: list[Any] = []
        settings = SimpleNamespace(
            commands=Commands(install=fake_tool_cmd("pass"), test=PYTEST),
            gates=GatesSettings(),
            default_branch="main",
        )
        self.project = cast(Project, settings)
        self.workspace = workspace

    def start(self, files: dict[str, str]) -> None:
        self.write(self.repo, files)
        self.attach(self.manager.create("T01", "Lend five", 1).path)

    def attach(self, tree: Path) -> None:
        self.tree = tree
        self.ctx = cast(
            RunContext,
            SimpleNamespace(
                project=self.project,
                worktree=SimpleNamespace(path=self.tree, base_sha="main"),
                worktrees=self.manager,
                workspace=self.workspace,
                sandbox=UNSANDBOXED,
                flags=Flags(),
                run=SimpleNamespace(id=1),
                run_log=SimpleNamespace(list_attempts=lambda _run: self.attempts),
            ),
        )

    def write(self, where: Path, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = where / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        self.commit(where)

    def commit(self, where: Path) -> None:
        run_git(where, "add", "--all")
        run_git(where, "commit", "--quiet", "--allow-empty", "-m", "work")

    def attempt(self) -> Any:
        number = len(self.attempts) + 1
        made = SimpleNamespace(
            id=number,
            number=number,
            run_id=1,
            ticket_id="T01",
            workspace=self.workspace,
            dir=f"runs/T01/{number:03d}",
        )
        (self.workspace / made.dir).mkdir(parents=True)
        self.attempts.append(made)
        return made

    def prove(self, keep: bool = True) -> BugProof | None:
        made = self.attempt()
        proof = bug_proof.prove(self.ctx, made)
        if proof and keep:
            data = {"bug_proof": vars(proof)}
            (self.workspace / made.dir / "gates.json").write_text(json.dumps(data), "utf-8")
        return proof

    def proved(self) -> BugProof:
        proof = self.prove()
        assert proof is not None
        return proof

    def state(self) -> tuple[Any, ...]:
        """Everything that has to stay: files, index, status, refs and worktrees."""
        seen: list[Any] = []
        for where in (self.repo, self.tree):
            files = {
                path.relative_to(where).as_posix(): path.read_bytes()
                for path in sorted(where.rglob("*"))
                if path.is_file() and ".git" not in path.relative_to(where).parts
            }
            index = Path(run_git(where, "rev-parse", "--absolute-git-dir").strip()) / "index"
            seen += [files, index.read_bytes(), run_git(where, "status", "--porcelain")]
        listed = run_git(self.repo, "worktree", "list", "--porcelain")
        return (*seen, listed, run_git(self.repo, "for-each-ref"))

    def gone(self) -> bool:
        return not (self.root / "demo" / PROOF_WORKTREE).exists()


@pytest.fixture
def bug(git_repo: Path, tmp_path: Path, isolated_git: None, git_identity: None) -> Bug:
    (tmp_path / "workspace").mkdir()
    return Bug(git_repo, tmp_path / "worktrees", tmp_path / "workspace")


@pytest.fixture
def listing(bug: Bug, tmp_path: Path) -> Callable[[], dict[str, str]]:
    """The test command only writes down what it finds, and passes."""
    out, script = tmp_path / "found.json", tmp_path / "found.py"
    script.write_text(
        "import json, os, sys\n"
        "found = {}\n"
        "for at, dirs, files in os.walk('.'):\n"
        "    for name in files + [d for d in dirs if os.path.islink(os.path.join(at, d))]:\n"
        "        path = os.path.relpath(os.path.join(at, name), '.').replace(os.sep, '/')\n"
        "        if path != '.git':\n"
        "            link = os.path.islink(path)\n"
        "            found[path] = 'link' if link else open(path, newline='').read()\n"
        "json.dump(found, open(sys.argv[1], 'w'))\n",
        encoding="utf-8",
    )
    bug.project.commands.test = shlex.join([PY, script.as_posix(), out.as_posix()])

    def read() -> dict[str, str]:
        found: dict[str, str] = json.loads(out.read_text(encoding="utf-8"))
        return found

    return read


# --- what comes out -------------------------------------------------------------------------


def test_a_test_that_shows_the_bug(bug: Bug) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    proof = bug.proved()
    assert (proof.status, proof.reason) == (GateStatus.PASSED, FAILS)
    assert proof.put == ("tests/test_desk.py",)
    assert proof.tests == ("tests/test_desk.py::test_limit",)
    assert "assert False" in proof.output and len(proof.output) <= bug_proof.OUTPUT_CHARS
    assert (bug.workspace / proof.log).is_file()
    assert bug.gone()


def test_a_test_that_passes_without_the_fix(bug: Bug) -> None:
    bug.start(OLD)
    bug.write(bug.tree, NOTHING)
    proof = bug.proved()
    assert (proof.status, proof.reason) == (GateStatus.FAILED, bug_proof.PASSES)
    row = bug_proof.row(proof)
    assert row.excerpt.startswith("The tests pass without the fix, so they don't show the bug\n\n")
    assert "on the code without the fix and ran the tests there: tests/test_desk.py." in row.excerpt
    assert row.detail and not row.failing_tests


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        (
            {
                "desk.py": FIX["desk.py"] + "LIMIT = 5\n",
                "tests/test_desk.py": "from desk import LIMIT\n",
            },
            "The tests can't be run on the old code: tests/test_desk.py can't be loaded",
        ),
        (
            {**FIX, "tests/test_desk.py": "import shelfmark\n" + LIMIT},  # a new package
            "The tests can't be run on the old code: tests/test_desk.py can't be loaded",
        ),
        (FIX, bug_proof.NO_TEST),
    ],
)
def test_what_cannot_be_decided(bug: Bug, files: dict[str, str], reason: str) -> None:
    bug.start(OLD)
    bug.write(bug.tree, files)
    proof = bug.proved()
    assert (proof.status, proof.reason) == (GateStatus.NOT_CHECKED, reason)
    assert bool(proof.output) is (files is not FIX)
    assert bug.gone()


@pytest.mark.parametrize(
    ("command", "how", "reason"),
    [
        ("test", "fail", "The test command fails on the old code but names no test"),
        ("test", "sleep", "The test command timed out on the old code"),
        ("test", "no-such-program-here", "The test command can't start on the old code"),
        ("install", "fail", "The install command fails on the old code"),
        ("install", "sleep", "The install command timed out on the old code"),
        ("install", "no-such-program-here", "The install command can't start on the old code"),
    ],
)
def test_commands_that_end_otherwise(bug: Bug, command: str, how: str, reason: str) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    line = how if how.startswith("no-") else f'{PY} -c "raise SystemExit(3)"'
    if how == "sleep":
        line = fake_tool_cmd("sleep")
        # Less than the model allows, so no test waits for 10 s.
        limits = {"install": 600, "lint": 300, "test": 900, command: 1}
        gates = {**vars(bug.project.gates), "command_timeouts": lambda: limits}
        vars(bug.project)["gates"] = SimpleNamespace(**gates)
    setattr(bug.project.commands, command, line)
    proof = bug.proved()
    assert (proof.status, proof.reason) == (GateStatus.NOT_CHECKED, reason)
    assert bug.gone()


def test_recorded_output_of_other_runners(bug: Bug, tmp_path: Path) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    script = tmp_path / "show.py"
    script.write_text(
        "import sys\nsys.stdout.buffer.write(open(sys.argv[1], 'rb').read())\nsys.exit(1)\n",
        encoding="utf-8",
    )
    logs = Path(__file__).parents[1] / "gates"
    for name, tests in (("jest", "2 tests fail"), ("vitest", "1 test fails"), ("cargo_test", "")):
        log = (logs / f"{name}.log").as_posix()
        bug.project.commands.test = shlex.join([PY, script.as_posix(), log])
        proof = bug.proved()
        assert proof.status is GateStatus.PASSED and proof.tests, name
        assert proof.reason.startswith(tests)


def test_rust_tests_beside_other_code(bug: Bug) -> None:
    lib = "pub fn borrow(n: u8) -> bool { n < 5 }\n"
    tests = (
        "#[cfg(test)]\nmod tests {\n    #[test]\n    fn lends() { assert!(super::borrow(1)); }\n}\n"
    )
    bug.start({"src/lib.rs": lib + tests})
    bug.write(bug.tree, {"src/lib.rs": lib.replace("<", "<=") + tests})
    assert bug.proved().reason == bug_proof.NO_TEST  # the tests themselves are as before
    more = tests.replace(
        "}\n}\n", "}\n    #[test]\n    fn limit() { assert!(super::borrow(5)); }\n}\n"
    )
    bug.write(bug.tree, {"src/lib.rs": lib.replace("<", "<=") + more})
    proof = bug.proved()
    assert (proof.status, proof.reason) == (GateStatus.NOT_CHECKED, bug_proof.RUST_BESIDE_CODE)


# --- which files are put there --------------------------------------------------------------


def test_which_files_are_put_there(bug: Bug, listing: Callable[[], dict[str, str]]) -> None:
    old = {
        **OLD,
        "tests/helper.py": "A = 1\n",
        "tests/test_moved.py": "one\ntwo\nthree\nfour\n",
        "tests/test_gone.py": "gone\n",
        "uv.lock": "old\n",
    }
    bug.start(old)
    (bug.tree / "tests/test_gone.py").unlink()
    (bug.tree / "tests/unit").mkdir()
    (bug.tree / "tests/test_moved.py").rename(bug.tree / "tests/unit/test_moved.py")
    new = {
        **SHOWS,
        "tests/helper.py": "A = 2\r\n",
        "tests/unit/test_moved.py": "one\ntwo\nthree\nfour\nfive\n",
        "tests/test_new.py": "new\n",
        "tests/data/Füße 1.json": "{}\n",
        "tests/uv.lock": "a lockfile\n",
        "tests/acceptance/T01.yaml": "case\n",
        ".spoolhq/tests/test_plan.py": "plan\n",
        "uv.lock": "new\n",
        "notes.md": "no test\n",
    }
    bug.write(bug.tree, new)
    bug.project.gates.acceptance_dir = "tests/acceptance"
    assert bug.proved().status is GateStatus.FAILED
    found = listing()
    put = {"tests/test_desk.py", "tests/helper.py", "tests/unit/test_moved.py"}
    put |= {"tests/test_new.py", "tests/data/Füße 1.json"}
    kept = {"README.md", "desk.py", "tests/test_gone.py", "uv.lock"}
    assert {name for name in found if name not in kept} == put
    assert {name: found[name] for name in put} == {name: new[name] for name in put}
    assert (found["desk.py"], found["uv.lock"]) == (old["desk.py"], "old\n")


def test_a_plan_that_the_worktree_hides_is_hidden_here_too(
    bug: Bug, listing: Callable[[], dict[str, str]]
) -> None:
    bug.start({**OLD, ".spoolhq/project.yaml": "plan\n"})
    assert not (bug.tree / ".spoolhq").exists()
    (bug.tree / "tests/test_desk.py").write_bytes(LIMIT.encode())
    run_git(bug.tree, "commit", "--quiet", "-m", "work", "--", "tests/test_desk.py")
    assert bug.proved().put == ("tests/test_desk.py",)
    assert listing()["tests/test_desk.py"] == LIMIT
    assert not [name for name in listing() if name.startswith(".spoolhq")]


@pytest.mark.usefixtures("symlinks")
def test_links_are_never_followed(
    bug: Bug, tmp_path: Path, listing: Callable[[], dict[str, str]]
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "test_desk.py").write_text("mine\n", encoding="utf-8")
    (bug.repo / "tests").mkdir()
    # On the old commit one test is a link, and so is a folder on the way to another.
    (bug.repo / "tests/test_desk.py").symlink_to(outside / "test_desk.py")
    (bug.repo / "tests/unit").symlink_to(outside, target_is_directory=True)
    bug.start({"desk.py": OLD["desk.py"]})
    (bug.tree / "tests/test_desk.py").unlink()
    (bug.tree / "tests/unit").unlink()
    # Without core.symlinks (Windows), git would keep the mode of a link for the new file.
    run_git(bug.tree, "rm", "--cached", "--quiet", "tests/test_desk.py", "tests/unit")
    (bug.tree / "tests/data.json").symlink_to(outside / "test_desk.py")
    bug.write(bug.tree, {**SHOWS, "tests/unit/test_desk.py": "unit\n"})
    proof = bug.proved()
    assert proof.put == ("tests/test_desk.py", "tests/unit/test_desk.py")
    assert proof.reason.endswith("; left out, since a link isn't followed: tests/data.json")
    found = listing()
    assert found["tests/test_desk.py"] == LIMIT and found["tests/unit/test_desk.py"] == "unit\n"
    assert "tests/data.json" not in found
    assert [path.name for path in outside.iterdir()] == ["test_desk.py"]
    assert (outside / "test_desk.py").read_text(encoding="utf-8") == "mine\n"


def test_a_path_that_leaves_the_folder(bug: Bug, tmp_path: Path) -> None:
    bug.start(OLD)

    def tree(mode: str, name: str, entry: str) -> str:
        """Written as it is: git's own commands refuse to make such a tree."""
        path = tmp_path / "entry"
        path.write_bytes(f"{mode} {name}\0".encode() + bytes.fromhex(entry))
        made = ("hash-object", "-t", "tree", "-w", "--literally", str(path))
        return run_git(bug.repo, *made).strip()

    blob = run_git(bug.tree, "rev-parse", "HEAD:desk.py").strip()
    top = tree("40000", "..", tree("100644", "test_out.py", blob))
    commit = run_git(bug.repo, "commit-tree", "-p", "main", "-m", "evil", top).strip()
    run_git(bug.repo, "update-ref", run_git(bug.tree, "symbolic-ref", "HEAD").strip(), commit)
    proof = bug.proved()
    assert proof.status is GateStatus.NOT_CHECKED and not proof.key
    assert proof.reason.startswith("The old code can't be set up for the tests: ")
    assert not (bug.root / "demo" / "test_out.py").exists() and bug.gone()


def test_what_main_changed_does_not_count(bug: Bug, listing: Callable[[], dict[str, str]]) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    bug.write(bug.repo, {"tests/test_other.py": "other\n", "shelf.py": "x\n"})
    run_git(bug.tree, "merge", "--quiet", "--no-edit", "main")
    assert bug.proved().put == ("tests/test_desk.py",)
    found = listing()
    assert found["shelf.py"] == "x\n" and found["desk.py"] == OLD["desk.py"]


# --- nothing else is touched ----------------------------------------------------------------


def test_the_checkout_the_worktree_and_the_branch_stay(bug: Bug) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    (bug.repo / "desk.py").write_text("mine\n", encoding="utf-8")
    (bug.repo / "new.txt").write_text("mine\n", encoding="utf-8")
    (bug.repo / "tests/test_desk.py").write_text("staged\n", encoding="utf-8")
    run_git(bug.repo, "add", "tests/test_desk.py")
    (bug.tree / "left.txt").write_text("left\n", encoding="utf-8")
    before = bug.state()
    assert bug.proved().status is GateStatus.PASSED
    assert bug.state() == before


def test_a_test_that_writes_and_leaves_a_process(bug: Bug, tmp_path: Path) -> None:
    bug.start(OLD)
    started = tmp_path / "ticks"
    loop = (
        f"import time\nwhile 1:\n open({started.as_posix()!r}, 'a').write('x')\n time.sleep(0.05)"
    )
    test = (
        "import os, subprocess, sys, time\n\n\ndef test_limit():\n    open('made', 'w').close()\n"
        f"    subprocess.Popen([sys.executable, '-c', {loop!r}])\n"
        f"    while not os.path.exists({started.as_posix()!r}):\n        time.sleep(0.02)\n"
        "    assert False\n"
    )
    bug.write(bug.tree, {**FIX, "tests/test_desk.py": test})
    before = bug.state()
    assert bug.proved().status is GateStatus.PASSED
    assert bug.state() == before and bug.gone()
    size = started.stat().st_size
    time.sleep(0.3)
    assert started.stat().st_size == size


# --- stopping, and a daemon that dies -------------------------------------------------------


@pytest.mark.parametrize("step", ["before", "install", "test"])
def test_cancelling(bug: Bug, tmp_path: Path, step: str) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    started = tmp_path / "started"
    if step == "before":
        bug.ctx.flags.cancel.set()
    else:
        script = tmp_path / "wait.py"
        text = f"import time\nopen({started.as_posix()!r}, 'w').close()\ntime.sleep(60)\n"
        script.write_text(text, encoding="utf-8")
        setattr(bug.project.commands, step, shlex.join([PY, script.as_posix()]))

        def stop() -> None:
            while not started.exists():
                time.sleep(0.02)
            bug.ctx.flags.cancel.set()

        threading.Thread(target=stop, daemon=True).start()
    before = bug.state()
    assert bug.prove() is None
    assert bug.state() == before and bug.gone()
    bug.ctx.flags.cancel.clear()
    bug.project.commands.install, bug.project.commands.test = fake_tool_cmd("pass"), PYTEST
    proof = bug.proved()
    assert (proof.status, proof.taken_from) == (GateStatus.PASSED, None)


@pytest.mark.parametrize("damaged", [False, True])
@pytest.mark.parametrize("step", ["put", "install", "test", "remove"])
def test_the_next_start_removes_what_a_dead_daemon_left(
    bug: Bug, home: Path, step: str, damaged: bool
) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    before = bug.state()
    left = bug.root / "demo" / PROOF_WORKTREE
    child = [sys.executable, "-m", "tests.services.runloop.proof_child", step]
    done = subprocess.run(  # noqa: S603 - argument list, our own module
        [*child, str(bug.repo), str(bug.root), str(bug.workspace)],
        cwd=Path(__file__).parents[3],
        env={**os.environ, "SPOOLHQ_HOME": str(home)},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert done.returncode == 1 and not done.stderr
    assert left.is_dir() and not list(bug.workspace.rglob("gates.json"))
    if damaged:
        (left / ".git").unlink()
    report = recover_worktrees(bug.manager, lambda ticket: ticket == "T01")
    assert PROOF_WORKTREE in [*report.removed, *report.removed_orphan]
    run_git(bug.repo, "worktree", "prune")
    assert bug.state() == before and bug.gone()


def test_what_is_left_is_no_problem_for_the_next_one(bug: Bug) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    left = bug.root / "demo" / PROOF_WORKTREE
    # The lock of git's background maintenance can vanish while it is copied.
    shutil.copytree(bug.repo, left, ignore=shutil.ignore_patterns("maintenance.lock"))
    assert bug.proved().reason == FAILS
    assert bug.gone()


def test_a_broken_sandbox_is_no_result(bug: Bug, monkeypatch: pytest.MonkeyPatch) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)

    def broken(*_args: Any, **_more: Any) -> None:
        raise SandboxError("bwrap: gone")

    monkeypatch.setattr(bug_proof, "run_gates", broken)
    with pytest.raises(SandboxError):
        bug.prove()
    assert bug.gone()


# --- used again -----------------------------------------------------------------------------


def test_the_result_is_used_again_until_something_it_depends_on_changes(bug: Bug) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    first = bug.proved()
    bug.write(bug.tree, {"desk.py": FIX["desk.py"] + "# more\n"})
    for _ in range(2):  # the second takes what the first took
        again = bug.proved()
        assert (again.taken_from, again.duration_s) == (1, 0.0)
        assert (again.tests, again.output) == (first.tests, first.output)
        said = bug_proof.row(again).excerpt.split("\n")[0]
        assert said == f"{FAILS} (as in attempt 1: nothing it depends on changed)"

    def fresh() -> None:
        assert bug.proved().taken_from is None
        assert bug.proved().taken_from == len(bug.attempts) - 1

    bug.write(bug.tree, {"tests/test_desk.py": LIMIT + "# more\n"})
    fresh()
    bug.project.commands.test = f"{PYTEST} -x"
    fresh()
    bug.project.commands.install = fake_tool_cmd("pass", "again")
    fresh()
    commit_file(bug.repo, "shelf.py", "x\n", "shelf")
    assert bug.proved().taken_from is not None  # main alone isn't the old code
    run_git(bug.tree, "merge", "--quiet", "--no-edit", "main")
    fresh()


def test_a_damaged_record_is_no_result(bug: Bug) -> None:
    bug.start(OLD)
    bug.write(bug.tree, SHOWS)
    bug.proved()
    kept = bug.workspace / bug.attempts[0].dir / "gates.json"
    for text in ("{", "[]", '{"bug_proof": {}}', '{"bug_proof": null}'):
        kept.write_text(text, encoding="utf-8")
        assert bug_proof.stored(bug.ctx, bug.attempts[0]) is None
