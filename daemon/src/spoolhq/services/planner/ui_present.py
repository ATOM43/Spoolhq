"""The approved UI spec on the default branch, which every feature starts from, and which part
of it is one feature's.

Nothing here reads ``UI.md``, so a fresh clone sees what the machine that planned before
sees. The committed files are untrusted: paths are built from checked screen ids.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from spoolhq.services.git import CommitFiles, GitError, branch_sha
from spoolhq.services.planner.model import PlannerError
from spoolhq.services.projects import Project
from spoolhq.services.uispec import (
    SCREENS_DIR,
    SPEC_FILE,
    UiSpec,
    changed_parts,
    is_ours,
    join_spec,
    narrowed,
    parse_ui_spec,
    screen_file,
)

# Stands in for a screen whose file can't be used, so that the others can still be read.
_STUB = "## Screen: {}\nroute: none\nstatus: existing\nsource: x\nreference: none\n"


@lru_cache(maxsize=8)  # the plan banner asks for it again and again
def committed_ui(repo: Path, sha: str) -> Mapping[str, str | None]:
    """The text of each file at the spec's paths in ``sha``; None for a link or a folder."""
    commit = CommitFiles(repo, sha)
    folder, _, name = SPEC_FILE.rpartition("/")
    paths = [SPEC_FILE] if name in commit.names(folder) else []
    paths += [f"{SCREENS_DIR}/{name}" for name in commit.names(SCREENS_DIR)]
    return {path: commit.read(path) for path in paths}


def our_files(there: Mapping[str, str | None]) -> dict[str, str]:
    return {path: text for path, text in there.items() if text is not None and is_ours(text)}


def spec_digest(files: Mapping[str, str]) -> str:
    """Of SpoolHQ's files at the spec's paths; another one means that the spec changed."""
    return hashlib.sha256(json.dumps(sorted(files.items())).encode("utf-8")).hexdigest()


def _read(files: dict[str, str]) -> tuple[UiSpec | None, dict[str, str]]:
    """The spec in ``files``, and what is wrong with it by file; None when that is more than
    single screens."""
    wrong: dict[str, str] = {}
    while True:
        found: dict[str, str] = {}
        try:
            # Approved screens are there or get built, so none of them needs a way in.
            parsed = parse_ui_spec(join_spec(files), reachable=())
        except KeyError as exc:
            found[str(exc.args[0])] = "it is missing"
        else:
            if parsed.spec is not None:
                return parsed.spec, wrong
            errors = [problem for problem in parsed.problems if problem.level == "error"]
            for problem in errors:
                name = problem.section.removeprefix("screen ").strip("'")
                if screen_file(name) in files.keys() - wrong.keys():
                    found.setdefault(screen_file(name), problem.why)
            if not found:
                return None, {SPEC_FILE: errors[0].message}
        wrong |= found
        files = files | {path: _STUB.format(Path(path).stem) for path in found}


@dataclass(frozen=True)
class PresentUi:
    commit: str | None
    """The default branch's; None while it has none."""
    digest: str
    spec: UiSpec | None
    """A screen whose file can't be used is only a stub in it. None without one that can be
    used."""
    wrong: Mapping[str, str]
    """What is wrong with it, by file. Nothing wrong and no spec: there is none."""

    @property
    def images(self) -> frozenset[str]:
        """The reference images that its screens use."""
        screens = self.spec.screens if self.spec else ()
        return frozenset(ref.path for screen in screens for ref in screen.references)


def read_present(settings: Project) -> PresentUi:
    """Raises GitError."""
    sha = branch_sha(settings.repo_path, settings.default_branch)
    files = our_files(committed_ui(settings.repo_path, sha)) if sha else {}
    spec, wrong = _read(files) if SPEC_FILE in files else (None, {})
    return PresentUi(sha, spec_digest(files), spec, wrong)


def present_ui(settings: Project) -> PresentUi:
    """Raises PlannerError."""
    try:
        return read_present(settings)
    except GitError as exc:
        raise PlannerError(f"cannot read the UI spec on {settings.default_branch}: {exc}") from exc


def committed_spec(settings: Project) -> tuple[UiSpec | None, Mapping[str, str]]:
    """The spec on the default branch, and what is wrong with it by file. Raises GitError."""
    present = read_present(settings)
    return present.spec, present.wrong


# --- one feature's part -----------------------------------------------------------------


@dataclass(frozen=True)
class UiWork:
    """What a feature's design run started from, and which part of the spec is the feature's.
    It stands in ``ui-spec.json`` and, for a plan made with it, in ``plan.json``."""

    feature: str
    commit: str | None
    present: str
    """The ``spec_digest`` that it started from."""
    screens: tuple[str, ...] | None = None
    """The feature's own; None when the whole spec was written, whose statuses then count."""
    shell: bool = False
    gone: tuple[str, ...] = ()
    assumptions: int = 0
    """How many the feature added."""

    def record(self) -> dict[str, Any]:
        return asdict(self)

    def narrow(self, spec: UiSpec) -> UiSpec:
        """``spec`` in which only the feature's own part has work."""
        return spec if self.screens is None else narrowed(spec, self.screens, self.shell)


def read_work(record: object) -> UiWork | None:
    """The ``feature`` in ``record``; None without one, or with one that can't be read."""
    found = record.get("feature") if isinstance(record, dict) else None
    if not isinstance(found, dict):
        return None
    try:
        work = UiWork(**found)
        if not isinstance(work.feature, str) or not isinstance(work.present, str):
            return None
        screens = None if work.screens is None else tuple(map(str, work.screens))
        gone, shell = tuple(map(str, work.gone)), bool(work.shell)
        return replace(
            work, screens=screens, gone=gone, shell=shell, assumptions=int(work.assumptions)
        )
    except (TypeError, ValueError):
        return None


def with_edits(settings: Project, work: UiWork | None, spec: UiSpec) -> UiWork | None:
    """``work`` with what the user changed in the draft ``spec`` since. Raises PlannerError."""
    if work is None or work.screens is None:
        return work
    present = present_ui(settings)
    if present.spec is None or present.digest != work.present:
        return work
    ids, shell = changed_parts(present.spec, spec)
    known = dict.fromkeys((*work.screens, *ids))
    there = {screen.id for screen in spec.screens}
    screens = tuple(i for i in known if i in there)
    return replace(work, screens=screens, shell=work.shell or shell)


def own_ids(work: UiWork | None) -> Sequence[str] | None:
    """For ``parse_ui_spec``: the screens of a draft that need a way in."""
    return None if work is None else work.screens


def own_part(spec: UiSpec, work: UiWork | None) -> UiSpec:
    """``spec`` with only the feature's screens, for what is told about them."""
    if work is None or work.screens is None:
        return spec
    return replace(spec, screens=tuple(s for s in spec.screens if s.id in work.screens))
