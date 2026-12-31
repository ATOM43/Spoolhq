"""The table of programs, and what is said about this system's."""

import hashlib
import re
from pathlib import Path

import pytest

from spoolhq.services.codegraph import program
from spoolhq.services.codegraph.program import RELEASES, Asset, Release, Status, status
from tests.conftest import TESTS_DIR

ROOT = TESTS_DIR.parents[1]


def test_the_table_is_the_build_that_the_repository_makes() -> None:
    newest = RELEASES[0]
    pins = (ROOT / "tools" / "graphify" / "pyproject.toml").read_text(encoding="utf-8")
    assert f'"graphifyy=={newest.version}"' in pins
    workflow = (ROOT / ".github" / "workflows" / "graphify.yml").read_text(encoding="utf-8")
    assert f"TAG: graphify-{newest.version}-" in workflow


def test_every_program_has_a_name_a_size_and_a_sum_of_its_own() -> None:
    assets = [asset for release in RELEASES for asset in release.assets.values()]
    assert assets
    assert all(re.fullmatch(r"graphify-[a-z0-9_-]+(\.exe)?", a.name) for a in assets)
    assert all(re.fullmatch(r"[0-9a-f]{64}", a.sha256) and a.size > 10_000_000 for a in assets)
    assert len({a.sha256 for a in assets}) == len(assets)


def test_the_status_follows_the_file(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert status(home) == Status("unavailable")
    body = b"program"
    asset = Asset("graphify-x", len(body), hashlib.sha256(body).hexdigest())
    monkeypatch.setattr(program, "RELEASES", (Release("1.0", 2, {program.system(): asset}),))
    missing = Status("not_downloaded", "1.0", 7)
    assert status(home) == missing

    path = home / "tools" / "graphify" / "1.0-2" / "graphify-x"
    path.parent.mkdir(parents=True)
    path.write_bytes(body)
    assert status(home) == Status("ready", "1.0", 7)
    path.write_bytes(b"PROGRAM")  # as long, but another one
    assert status(home) == missing
