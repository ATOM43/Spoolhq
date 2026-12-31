"""The Graphify programs SpoolHQ knows: one for each system, from the release that
``.github/workflows/graphify.yml`` makes (docs/packaging.md#graphify). Nothing else is ever
downloaded or started, and no setting changes the table.
"""

import hashlib
import platform
import re
import shutil
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ADDRESS = "https://github.com/ATOM43/Spoolhq/releases/download"
FOLDER = "tools/graphify"
"""In the SpoolHQ home; one folder for each ``<version>-<revision>``."""
_FOLDER_NAME = re.compile(r"(\d+(?:\.\d+)*)-(\d+)")


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Release:
    version: str
    """Graphify's."""
    revision: int
    """Counts our builds of the same version."""
    assets: Mapping[tuple[str, str], Asset]
    """By ``sys.platform`` and machine; a system whose build failed isn't there."""

    @property
    def id(self) -> str:
        return f"{self.version}-{self.revision}"


@dataclass(frozen=True)
class Program:
    """A release's program for this system, whether it is there or not."""

    release: Release
    asset: Asset
    path: Path

    @property
    def url(self) -> str:
        return f"{ADDRESS}/graphify-{self.release.id}/{self.asset.name}"

    @property
    def title(self) -> str:
        return f"Graphify {self.release.version}"

    def intact(self) -> bool:
        """It is there and its SHA-256 is the table's. A link counts as changed."""
        try:
            if self.path.is_symlink() or self.path.stat().st_size != self.asset.size:
                return False
            with self.path.open("rb") as file:
                return hashlib.file_digest(file, "sha256").hexdigest() == self.asset.sha256
        except OSError:
            return False


RELEASES: tuple[Release, ...] = (
    Release(
        "0.9.92",
        2,
        {
            ("linux", "x86_64"): Asset(
                "graphify-x86_64-unknown-linux-gnu",
                44_490_400,
                "f74f2a0999df15863f7f9719d1fd9efa989c8bbb9749ac6df1f091c6d18646e8",
            ),
            ("win32", "amd64"): Asset(
                "graphify-x86_64-pc-windows-msvc.exe",
                35_894_920,
                "f1ebd338bc10c61eea945db9e9504414dc59bfb42f6120c7c2bec728bbe7beeb",
            ),
            ("darwin", "arm64"): Asset(
                "graphify-aarch64-apple-darwin",
                27_949_808,
                "4b8ec305bda1928dcb5986cafa17aacc22ea263d57c0efbeb45a9c5fb7d93b95",
            ),
            ("darwin", "x86_64"): Asset(
                "graphify-x86_64-apple-darwin",
                30_854_992,
                "4a4df1a623626d1d1d2e6e7c7e893d75b2ba2e039413570d1eb39aef0e894d69",
            ),
        },
    ),
)
"""Newest first. The one before stays in the table, so it can be used while the newest one
can't be fetched."""


def system() -> tuple[str, str]:
    return sys.platform, platform.machine().lower()


def programs(home: Path) -> list[Program]:
    """This system's programs, newest first; empty when it has none."""
    root, here = home / FOLDER, system()
    return [
        Program(release, asset, root / release.id / asset.name)
        for release in RELEASES
        if (asset := release.assets.get(here))
    ]


@dataclass(frozen=True)
class Status:
    """What ``spool agents`` and the app say."""

    state: Literal["ready", "not_downloaded", "unavailable"]
    version: str | None = None
    size: int | None = None


def status(home: Path) -> Status:
    """Looks only; never downloads or starts anything."""
    found = programs(home)
    if not found:
        return Status("unavailable")
    newest = found[0]
    state: Literal["ready", "not_downloaded"] = "ready" if newest.intact() else "not_downloaded"
    return Status(state, newest.release.version, newest.asset.size)


def megabytes(size: int) -> str:
    return f"{size / 1_000_000:.0f} MB"


def _order(name: str) -> tuple[tuple[int, ...], int] | None:
    match = _FOLDER_NAME.fullmatch(name)
    return (tuple(int(n) for n in match[1].split(".")), int(match[2])) if match else None


def remove_older(used: Program) -> None:
    """Remove the folders of versions before ``used``, which just made a map. A newer one, of
    another SpoolHQ with the same home, stays."""
    current = _order(used.release.id)
    for folder in used.path.parent.parent.iterdir():
        order = _order(folder.name)
        if order is not None and current is not None and order < current:
            shutil.rmtree(folder, ignore_errors=True)
