"""A manifest changes in a part its lockfile records, but no dependency does (T131)."""

import json
from pathlib import Path

import pytest

from spoolhq.services.runloop.lock_parts import changed_parts, unseen_changes
from spoolhq.services.runloop.lock_text import describe_lock
from spoolhq.services.runs import AttemptKind, AttemptStatus, RunRegistry, RunStatus
from tests.conftest import fake_tool_cmd, run_git
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_local_dependencies import write
from tests.services.runloop.test_locking import commit, configure
from tests.services.runloop.test_machine import log_of, run_once

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

CARGO = '[package]\nname = "app"\nversion = "0.1.0"\ndescription = "An app"\n'
PYPROJECT = (
    '[project]\nname = "app"\nversion = "0.1.0"\ndescription = "An app"\n'
    'requires-python = ">=3.12"\ndependencies = ["httpx==0.28.1"]\n'
)
PACKAGE = json.dumps({"name": "web", "version": "1.0.0", "description": "x", "scripts": {}})
GROUP = '[dependency-groups]\n{} = ["pytest==8.0.0"]\n'


@pytest.mark.parametrize(
    ("path", "before", "after", "parts"),
    [
        ("Cargo.toml", CARGO, CARGO.replace("0.1.0", "0.2.0"), ["version"]),
        ("Cargo.toml", CARGO, CARGO.replace('"app"', '"tool"'), ["name"]),
        ("Cargo.toml", CARGO, CARGO.replace("An app", "A tool"), []),
        ("Cargo.toml", CARGO, CARGO + "[features]\nfast = []\n", ["features"]),
        ("Cargo.toml", CARGO, CARGO + '[workspace]\nmembers = ["a"]\n', ["workspace"]),
        ("Cargo.toml", CARGO, CARGO + '[lints.rust]\nunsafe_code = "forbid"\n', []),
        ("pyproject.toml", PYPROJECT, PYPROJECT.replace("0.1.0", "0.2.0"), ["version"]),
        ("pyproject.toml", PYPROJECT, PYPROJECT.replace("An app", "A tool"), []),
        ("pyproject.toml", PYPROJECT, PYPROJECT.replace("3.12", "3.13"), ["requires-python"]),
        ("pyproject.toml", PYPROJECT, PYPROJECT + "[tool.ruff]\nline-length = 90\n", []),
        (
            "pyproject.toml",
            PYPROJECT + GROUP.format("dev"),
            PYPROJECT + GROUP.format("test"),
            ["optional groups"],
        ),
        ("web/package.json", PACKAGE, PACKAGE.replace("1.0.0", "1.1.0"), ["version"]),
        ("web/package.json", PACKAGE, PACKAGE.replace('"x"', '"y"'), []),
        ("Cargo.toml", CARGO, CARGO.replace('version = "0.1.0"', "version = [1]"), ["version"]),
    ],
)
def test_the_parts_a_lockfile_records(
    repo: Path, path: str, before: str, after: str, parts: list[str]
) -> None:
    write(repo, {path: before})
    base = write(repo, {path: after})
    assert changed_parts(repo, base) == [f"{part} in {path}" for part in parts]
    assert unseen_changes(repo, base) == []


@pytest.mark.parametrize(
    ("path", "text", "name"),
    [
        ("Cargo.toml", CARGO + '[patch.crates-io]\nserde = { git = "https://x" }\n', ""),
        ("Cargo.toml", CARGO + '[target."cfg(unix)".dependencies]\nevil = "=1.0.0"\n', "evil"),
        ("pyproject.toml", PYPROJECT + '[tool.uv]\nindex-url = "https://x"\n', ""),
        ("pyproject.toml", PYPROJECT + '[tool.uv.sources]\nhttpx = { git = "https://x" }\n', ""),
        ("pyproject.toml", PYPROJECT + '[build-system]\nrequires = ["evil==1"]\n', "evil"),
        (".npmrc", "registry=https://x\n", ""),
        (".cargo/config.toml", '[source.crates-io]\nreplace-with = "x"\n', ""),
        ("pnpm-workspace.yaml", "packages: [web]\noverrides: {a: 1.0.0}\n", ""),
    ],
)
def test_what_could_fetch_another_package_is_seen(
    repo: Path, path: str, text: str, name: str
) -> None:
    write(repo, {"Cargo.toml": CARGO, "pyproject.toml": PYPROJECT})
    base = write(repo, {path: text})
    [change] = unseen_changes(repo, base)
    assert (change["manifest"], change["name"]) == (path, name or "package settings")
    base = write(repo, {"pnpm-workspace.yaml": "packages: [web, app]\n"})
    assert not [c for c in unseen_changes(repo, base) if path != "pnpm-workspace.yaml"]


@pytest.mark.parametrize(
    ("path", "text", "lockfile"),
    [("Cargo.toml", CARGO, "Cargo.lock"), ("pyproject.toml", PYPROJECT, "uv.lock")],
)
def test_a_changed_version_locks_without_approval_and_a_description_does_not(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    projects_dir: Path,
    path: str,
    text: str,
    lockfile: str,
) -> None:
    commit(repo, path, text, "manifest")
    commit(repo, lockfile, "old\n", "lockfile")
    configure(projects_dir, lock=fake_tool_cmd("write", lockfile, "new\n"))
    loop, _ = make_loop(
        [
            transcripts.implement({path: text.replace("An app", "A tool"), "hello.py": "x = 1\n"}),
            transcripts.implement({path: text.replace("0.1.0", "0.2.0"), "hello.py": "x = 2\n"}),
        ],
        [transcripts.review("approve")] * 2,
    )
    described = run_once(loop)
    versioned = run_once(loop)

    log = log_of(registry)
    assert [log.get_run(r.id).status for r in (described, versioned)] == [RunStatus.DONE] * 2
    assert log.list_attempts(described.id)[0].lock is None
    [attempt] = log.list_attempts(versioned.id)
    record = attempt.lock or {}
    assert (record["status"], record["files"], record["approved_by"]) == ("locked", [lockfile], "")
    assert record["parts"] == [f"version in {path}"]
    assert f"for version in {path}" in describe_lock(record)
    assert run_git(repo, "show", f"{record['commit']}:{lockfile}") == "new\n"


def test_without_a_lock_command_nothing_happens(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    projects_dir: Path,
) -> None:
    commit(repo, "Cargo.toml", CARGO, "manifest")
    configure(projects_dir)
    changed = transcripts.implement(
        {"Cargo.toml": CARGO.replace("0.1.0", "0.2.0"), "hello.py": "x = 1\n"}
    )
    loop, _ = make_loop([changed], [transcripts.review("approve")])
    run = run_once(loop)
    [attempt] = log_of(registry).list_attempts(run.id)
    assert (attempt.status, attempt.lock) == (AttemptStatus.APPROVED, None)


@pytest.mark.parametrize("answer", ["approve", "reject"])
def test_a_source_changed_beside_the_version_waits_for_a_person(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    projects_dir: Path,
    answer: str,
) -> None:
    commit(repo, "Cargo.toml", CARGO, "manifest")
    commit(repo, "Cargo.lock", "old\n", "lockfile")
    configure(projects_dir, lock=fake_tool_cmd("write", "Cargo.lock", "new\n"))
    patched = CARGO.replace("0.1.0", "0.2.0") + '[patch.crates-io]\na = { git = "https://x" }\n'
    loop, _ = make_loop(
        [
            transcripts.implement({"Cargo.toml": patched, "hello.py": "x = 1\n"}),
            transcripts.implement(),
        ],
        [transcripts.review("approve")],
    )
    run = run_once(loop)
    log = log_of(registry)
    held = log.get_run(run.id)
    assert held.status is RunStatus.AWAITING_APPROVAL
    assert "package settings" in (held.reason or "")
    assert run_git(repo, "show", "main:Cargo.lock") == "old\n"
    if answer == "approve":
        loop.approve("demo", "T01")
        loop.wait("demo", 60)
        locked = log.list_attempts(run.id)[1]
        assert (locked.kind, (locked.lock or {})["status"]) == (AttemptKind.LOCK, "locked")
    else:
        loop.reject("demo", "T01", "no patches")
        loop.wait("demo", 60)
        record = log.list_attempts(run.id)[0].lock or {}
        assert record["status"] == "declined"
        assert "patch" not in run_git(repo, "show", f"{record['commit']}:Cargo.toml")
    assert log.get_run(run.id).status is RunStatus.DONE
