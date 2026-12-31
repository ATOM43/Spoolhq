"""The code graph cache: full build, incremental update, atomic save, rebuild, failures."""

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.core.daemon_lock import acquire_lock
from spoolhq.services.codegraph import cache, tool
from spoolhq.services.codegraph.cache import POINTER, CodeMap, cache_dir
from spoolhq.services.codegraph.errors import GraphifyError, NoCodeMap, Stopped
from tests.conftest import FakeGraphify, patch_module

COMMAND = cache._command  # ``fake_graphify`` replaces it


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "checkout"
    path.mkdir()
    (path / "hello.py").write_text("def hello():\n    return 'hi'\n", encoding="utf-8")
    return path


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    path = tmp_path / "workspace"
    path.mkdir()
    return path


@pytest.fixture
def refresh(home: Path) -> Callable[..., CodeMap]:
    return lambda source, workspace, **more: cache.refresh(source, workspace, home, **more)


def pointer(workspace: Path) -> dict[str, str]:
    data: dict[str, str] = json.loads((cache_dir(workspace) / POINTER).read_text("utf-8"))
    return data


def builds(workspace: Path) -> list[str]:
    return sorted(p.name for p in cache_dir(workspace).iterdir() if p.is_dir())


@pytest.mark.integration
def test_first_a_full_build_then_updates_against_the_saved_cache(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    first = refresh(source, workspace)
    assert first.kind == "full"
    assert first.text.startswith("## Summary\n")
    assert pointer(workspace)["version"] == "0.9.92-1"
    assert builds(workspace) == [pointer(workspace)["build"]]

    second = refresh(source, workspace)
    assert second.kind == "update"
    assert fake_graphify.commands() == ["full", "cluster", "update", "cluster"]
    # Graphify runs with --out in the cache, from the cache: nothing lands in the checkout.
    assert sorted(p.name for p in source.iterdir()) == ["hello.py"]
    for call in fake_graphify.calls():
        assert Path(call["cwd"]).parent == cache_dir(workspace)
    update = fake_graphify.calls()[-2]["argv"]
    assert update[:3] == ["extract", str(source), "--code-only"]
    assert "--force" not in update
    assert builds(workspace) == [pointer(workspace)["build"]]  # the old build is gone


@pytest.mark.integration
def test_a_failing_update_deletes_the_cache_and_rebuilds_once(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    refresh(source, workspace)
    old = pointer(workspace)["build"]
    fake_graphify.configure(fail=["update"])

    rebuilt = refresh(source, workspace)

    assert rebuilt.kind == "full"
    assert fake_graphify.commands()[2:] == ["update", "full", "cluster"]
    assert pointer(workspace)["build"] != old
    assert builds(workspace) == [pointer(workspace)["build"]]


@pytest.mark.integration
def test_a_failing_rebuild_carries_on_without_a_map(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    refresh(source, workspace)
    fake_graphify.configure(fail=["update", "full"])

    with pytest.raises(NoCodeMap, match="graphify extract exited with code 1"):
        refresh(source, workspace)

    assert fake_graphify.commands()[2:] == ["update", "full"]
    assert not (cache_dir(workspace) / POINTER).exists()
    assert builds(workspace) == []


@pytest.mark.integration
def test_a_failing_report_is_a_failed_build(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    fake_graphify.configure(fail=["cluster"])
    with pytest.raises(NoCodeMap, match="cluster-only exited"):
        refresh(source, workspace)
    assert builds(workspace) == []


@pytest.mark.integration
def test_a_cache_from_another_version_is_discarded(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    fake_graphify.release = "0.9.80-1"
    refresh(source, workspace)
    assert pointer(workspace)["version"] == "0.9.80-1"

    fake_graphify.release = "0.9.92-1"
    rebuilt = refresh(source, workspace)

    assert rebuilt.kind == "full"
    assert pointer(workspace)["version"] == "0.9.92-1"
    assert len(builds(workspace)) == 1


@pytest.mark.integration
def test_a_crash_while_saving_leaves_the_previous_cache(
    fake_graphify: FakeGraphify,
    source: Path,
    workspace: Path,
    refresh: Callable[..., CodeMap],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refresh(source, workspace)
    before = pointer(workspace)

    def crash(*_args: object) -> None:
        raise KeyboardInterrupt  # the process dies between the rename and the pointer

    with monkeypatch.context() as patch:
        patch_module(patch, cache, "os", replace=crash)
        with pytest.raises(KeyboardInterrupt):
            refresh(source, workspace)

    assert pointer(workspace) == before
    assert (cache_dir(workspace) / before["build"] / "graphify-out" / "graph.json").is_file()
    after = refresh(source, workspace)  # the next refresh updates from it, and tidies up
    assert after.kind == "update"
    assert builds(workspace) == [pointer(workspace)["build"]]
    assert [p.name for p in cache_dir(workspace).iterdir() if p.name.endswith(".tmp")] == []


@pytest.mark.integration
def test_a_save_error_still_returns_the_map(
    fake_graphify: FakeGraphify,
    source: Path,
    workspace: Path,
    refresh: Callable[..., CodeMap],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_args: object) -> None:
        raise OSError("disk full")

    patch_module(monkeypatch, cache, "os", replace=fail)
    assert refresh(source, workspace).text
    assert not (cache_dir(workspace) / POINTER).exists()


@pytest.mark.integration
def test_a_hanging_graphify_is_stopped_at_the_timeout(
    fake_graphify: FakeGraphify,
    source: Path,
    workspace: Path,
    refresh: Callable[..., CodeMap],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tool, "FULL_TIMEOUT_S", 1.0)
    fake_graphify.configure(sleep=60)
    with pytest.raises(NoCodeMap, match="timed out after 1 s"):
        refresh(source, workspace)
    assert builds(workspace) == []


@pytest.mark.integration
def test_a_busy_cache_gives_no_map(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    cache_dir(workspace).mkdir(parents=True)
    with (
        acquire_lock(cache_dir(workspace) / "lock"),
        pytest.raises(NoCodeMap, match="in use by another run"),
    ):
        refresh(source, workspace)
    assert fake_graphify.commands() == []


@pytest.mark.integration
def test_a_cancel_stops_graphify_and_keeps_the_cache(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    refresh(source, workspace)
    before = pointer(workspace)
    fake_graphify.configure(sleep=60)
    started = time.monotonic()
    with pytest.raises(Stopped):
        refresh(source, workspace, stopped=lambda: len(fake_graphify.calls()) == 3)
    assert time.monotonic() - started < 30
    assert pointer(workspace) == before
    assert builds(workspace) == [before["build"]]


@pytest.mark.integration
def test_it_says_when_it_maps(
    fake_graphify: FakeGraphify, source: Path, workspace: Path, refresh: Callable[..., CodeMap]
) -> None:
    lines: list[str] = []
    refresh(source, workspace, say=lines.append)
    assert lines == ["mapping the code"]


@pytest.mark.integration
def test_a_link_as_the_report_is_never_followed(
    fake_graphify: FakeGraphify,
    source: Path,
    workspace: Path,
    refresh: Callable[..., CodeMap],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cache, "read_repo_text", lambda path: None)  # what a link gives
    with pytest.raises(NoCodeMap, match="wrote no graphify-out/GRAPH_REPORT.md"):
        refresh(source, workspace)


def test_only_linux_has_the_sandbox_and_only_our_program_runs(
    fake_graphify: FakeGraphify, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = fake_graphify.program()
    patch_module(monkeypatch, cache, "sys", platform="darwin")
    assert COMMAND(program, tmp_path, tmp_path, tmp_path) == [str(program.path)]


def test_a_command_that_cannot_start(tmp_path: Path) -> None:
    with pytest.raises(GraphifyError, match="cannot start graphify"):
        tool.run([str(tmp_path / "missing")], ["--version"], cwd=tmp_path, timeout=5)


def test_graphify_runs_offline_without_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    script = "import os, json; print(json.dumps(dict(os.environ)))"
    env = json.loads(tool.run([sys.executable, "-c", script], [], cwd=tmp_path, timeout=30))
    assert env["GRAPHIFY_BACKEND"] == "none"
    assert "ANTHROPIC_API_KEY" not in env
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-test"
