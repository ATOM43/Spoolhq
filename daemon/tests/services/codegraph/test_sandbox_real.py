"""What Graphify could and couldn't do in its real sandbox, with a small program in its
place. Linux only: it needs ``bwrap``, and fails without it. The folders are under
``/var/tmp``, since the sandbox hides ``/tmp``."""

import hashlib
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from spoolhq.services.codegraph import cache, program, sandbox, tool
from spoolhq.services.codegraph.cache import cache_dir, refresh
from spoolhq.services.codegraph.program import Asset, Release

if sys.platform != "linux":
    pytest.skip("bubblewrap exists only on Linux", allow_module_level=True)

pytestmark = pytest.mark.integration

PROGRAM = """#!/bin/sh
[ "$1" = extract ] || { echo '## Summary' > graphify-out/GRAPH_REPORT.md; exit 0; }
mkdir -p graphify-out
{
  for path in %(paths)s; do cat "$path" && echo "read $path"; done
  echo x > "$2/written" && echo wrote the code
  tail -n +3 /proc/net/dev
  env
} > graphify-out/seen.txt 2>/dev/null
exit 0
"""


@pytest.fixture
def user() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(dir="/var/tmp") as folder:  # noqa: S108
        yield Path(folder).resolve()


def test_it_sees_only_the_code_and_writes_only_its_output(
    user: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, code, git = user / ".spoolhq", user / "code", user / "repo" / ".git"
    secrets = [home / "token", user / ".ssh" / "id", git / "config", user / "elsewhere"]
    for path in secrets:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("SECRET", encoding="utf-8")
    code.mkdir()
    (code / "a.py").write_text("CODE", encoding="utf-8")
    (code / "link").symlink_to(user / "elsewhere")
    (code / ".git").write_bytes(f"gitdir: {git}/worktrees/T01\n".encode())  # as in a worktree
    paths = [*secrets, code / "link", code / "a.py", "/etc/passwd"]
    body = (PROGRAM % {"paths": " ".join(f"'{path}'" for path in paths)}).encode()
    asset = Asset("graphify-test", len(body), hashlib.sha256(body).hexdigest())
    monkeypatch.setattr(program, "RELEASES", (Release("1.0", 1, {program.system(): asset}),))
    path = program.programs(home)[0].path
    path.parent.mkdir(parents=True)
    path.write_bytes(body)
    path.chmod(0o700)
    # One on PATH is never looked at.
    planted = user / "bin" / "graphify"
    planted.parent.mkdir()
    planted.write_text(f"#!/bin/sh\ntouch {user}/started\n", encoding="utf-8")
    planted.chmod(0o755)
    monkeypatch.setenv("PATH", f"{planted.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SPOOLHQ_SECRET", "SECRET")

    refresh(code, user / "workspace", home)

    [build] = [p for p in cache_dir(user / "workspace").iterdir() if p.is_dir()]
    seen = (build / cache.OUT / "seen.txt").read_text(encoding="utf-8")
    assert "SECRET" not in seen
    assert [line for line in seen.splitlines() if "read " in line] == [f"CODEread {code}/a.py"]
    assert "wrote the code" not in seen
    assert not (code / "written").exists()
    # Its own network, with nothing but a loopback.
    assert [line.split(":")[0].strip() for line in seen.splitlines() if ": " in line] == ["lo"]
    assert "HOME=/tmp" in seen
    assert not (user / "started").exists()


def test_a_checkouts_own_git_folder_is_hidden_but_for_its_ignores(user: Path) -> None:
    code, out = user / "code", user / "out"
    (code / ".git" / "info").mkdir(parents=True)
    out.mkdir()
    (code / ".git" / "config").write_text("url = https://me:SECRET@host", encoding="utf-8")
    (code / ".git" / "info" / "exclude").write_text("local/", encoding="utf-8")
    command = sandbox.wrapped(Path("/usr/bin/find"), code, out, user / ".spoolhq")
    seen = tool.run(command, [str(code / ".git"), "-type", "f"], cwd=out, timeout=30)
    assert seen.split() == [str(code / ".git" / "info" / "exclude")]
