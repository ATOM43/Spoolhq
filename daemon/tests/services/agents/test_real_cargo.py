"""A real cargo finds the gates' crates with the implementer's environment, a read-only
``CARGO_HOME`` and no network (T128)."""

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy
from spoolhq.services.agents.codex_config import child_env
from spoolhq.services.gates import Bubblewrap

pytestmark = pytest.mark.integration

MANIFEST = """\
[package]
name = "probe"
version = "0.1.0"
edition = "2021"

[dependencies]
itoa = "=1.0.15"
"""
SOURCE = '#[test]\nfn five() {\n    assert_eq!(itoa::Buffer::new().format(5), "5");\n}\n'


def rust_project(folder: Path, cargo_home: Path) -> str | None:
    """A crate with one registry dependency in ``folder``, fetched into ``cargo_home`` as the
    gates' install does; why that can't be done here, or None."""
    (folder / "src").mkdir(parents=True)
    (folder / "Cargo.toml").write_text(MANIFEST, encoding="utf-8")
    (folder / "src" / "lib.rs").write_text(SOURCE, encoding="utf-8")
    (folder / "justfile").write_text("test:\n    cargo test\n", encoding="utf-8")
    cargo = shutil.which("cargo")
    if cargo is None:
        return "cargo is not installed"
    cargo_home.mkdir(parents=True)
    env = {**os.environ, "CARGO_HOME": str(cargo_home)}
    done = subprocess.run(  # noqa: S603
        [cargo, "fetch"], cwd=folder, env=env, capture_output=True, text=True, timeout=120
    )
    return None if done.returncode == 0 else f"cargo can't fetch the crate: {done.stderr[-300:]}"


@pytest.mark.skipif(sys.platform != "linux", reason="bubblewrap exists only on Linux")
def test_cargo_test_passes_offline_with_the_implementers_environment(
    tmp_path: Path, home: Path
) -> None:
    worktree = tmp_path / "wt"
    homes = Bubblewrap(home, tmp_path / "gate-cache").tool_homes
    if problem := rust_project(worktree, homes["CARGO_HOME"]):
        pytest.skip(problem)
    login = homes["CARGO_HOME"] / "credentials.toml"
    login.write_text("fake", encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    policy = AgentPolicy.for_worktree(
        worktree, {"test": "cargo test"}, home, git_dir=home.parent / "main" / ".git"
    )
    policy = policy.with_tools(scratch, homes)
    assert str(login) in policy.denied_read_paths
    env = {**child_env(os.environ, platform="linux"), **policy.tool_env()}

    def offline(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        cache = str(tmp_path / "gate-cache")
        bwrap = ["bwrap", "--unshare-net", "--bind", "/", "/", "--dev", "/dev"]
        bwrap += ["--ro-bind", cache, cache, "--ro-bind", "/dev/null", str(login), "--"]
        return subprocess.run(  # noqa: S603
            [*bwrap, *argv], cwd=worktree, env=env, capture_output=True, text=True, timeout=120
        )

    done = offline(["cargo", "test"], env)
    assert done.returncode == 0, done.stderr
    assert "1 passed" in done.stdout
    assert (worktree / "target").is_dir()  # nothing in the environment moves it
    assert offline(["touch", str(homes["CARGO_HOME"] / "x")], env).returncode != 0
    # Without the folder, what the agent had before.
    without = offline(["cargo", "test"], {**env, "CARGO_HOME": str(tmp_path / "empty")})
    assert without.returncode != 0
    assert "no matching package named `itoa` found" in without.stderr
