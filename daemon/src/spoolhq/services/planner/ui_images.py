"""The user's reference images as the Spec tab manages them: the list, adding, removing and
describing one.

An image goes straight to the default branch, never as a loose file into the checkout, whose
uncommitted files would stop every ticket's merge. What the user says about an image is kept
in the workspace (``.spoolhq/ui-images.json``), never in the repository. File names, contents
and notes are untrusted.
"""

import base64
import binascii
import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field, ValidationError

from spoolhq.services.agents import AgentPolicy, PolicyError, with_images
from spoolhq.services.agents.images import (
    ENDINGS,
    MAX_IMAGE_BYTES,
    MAX_IMAGES,
    SIGNATURES,
    symlink_in,
)
from spoolhq.services.git import (
    CommitFiles,
    GitError,
    checked_out,
    commit_files,
    commit_on,
)
from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.planner.ui_answer import MAX_SHOWS
from spoolhq.services.planner.ui_spec import reference_files
from spoolhq.services.projects import Project, edit_lock
from spoolhq.services.projects.yaml_io import write_atomic

ABOUT_FILE = ".spoolhq/ui-images.json"
ADDED = "docs: add UI reference {}"
REMOVED = "docs: remove UI reference {}"
NOT_AN_IMAGE = "not a PNG or JPEG"
_NAME_RE = re.compile(r"[A-Za-z0-9 _-][A-Za-z0-9 ._-]{0,99}")
NAME_RULE = (
    "the file name may have letters, digits, spaces, '.', '_' and '-', at most 100 characters, "
    "no leading dot, and must end in .png, .jpg or .jpeg"
)


class UiImageError(PlannerError):
    """A refused change to the reference images; nothing was changed unless it says so."""

    def __init__(
        self,
        message: str,
        code: Literal["invalid", "exists", "conflict", "not_found"] = "conflict",
    ) -> None:
        super().__init__(message)
        self.code = code


def _note(value: str | None) -> str | None:
    value = one_line(value or "")
    value.encode("utf-8")  # half a surrogate pair raises a ValueError
    if len(value) > MAX_SHOWS:
        raise ValueError(f"has {len(value)} characters, at most {MAX_SHOWS}")
    return value or None


class ImageAbout(BaseModel):
    """What the user says about one image."""

    note: Annotated[str | None, AfterValidator(_note)] = Field(
        default=None, description="What it shows: one line, at most 200 characters."
    )
    view: Literal["current", "target"] | None = Field(
        default=None, description="How the app looks now, or how it should look."
    )


@dataclass(frozen=True)
class UiImage:
    name: str
    """Its path in the reference folder."""
    size: int
    committed: bool
    about: ImageAbout
    problem: str | None
    """Why this file stops the design run."""


@dataclass(frozen=True)
class UiImages:
    folder: str
    images: tuple[UiImage, ...]
    skipped: tuple[tuple[str, str], ...]
    """The files the design run leaves out, each with the reason."""


@contextmanager
def _refusals() -> Iterator[None]:
    try:
        yield
    except UiImageError:
        raise
    except (GitError, OSError, PlannerError) as exc:
        raise UiImageError(str(exc)) from exc


# --- what is there ----------------------------------------------------------------------


def _folder(settings: Project) -> PurePosixPath:
    return PurePosixPath(settings.context.ui_references_dir)


def _names(settings: Project, paths: Sequence[str]) -> list[str]:
    return [PurePosixPath(path).relative_to(_folder(settings)).as_posix() for path in paths]


def _image_names(settings: Project) -> list[str]:
    return _names(settings, reference_files(settings).images)


def _problem(policy: AgentPolicy, folder: str, path: str) -> str | None:
    try:
        with_images(policy, folder, [path])
    except PolicyError as exc:
        return str(exc).rpartition(": ")[2]
    return None


def list_ui_images(settings: Project, workspace: Path, home: Path) -> UiImages:
    """Every image the design run would get, subfolders included, and the files it skips."""
    repo, folder = settings.repo_path, settings.context.ui_references_dir
    policy = AgentPolicy.read_only_for(repo, home, role="planner")
    with _refusals():
        found = reference_files(settings)
        committed = CommitFiles(repo, "HEAD").files()
        about = _read_about(workspace)
        images = tuple(
            UiImage(
                name,
                (repo / path).lstat().st_size,
                path in committed,
                about.get(name, ImageAbout()),
                _problem(policy, folder, path),
            )
            for path, name in zip(found.images, _names(settings, found.images), strict=True)
        )
        skipped = tuple((name, NOT_AN_IMAGE) for name in _names(settings, found.skipped))
    return UiImages(_folder(settings).as_posix(), images, skipped)


# --- the commits ------------------------------------------------------------------------


def _checked(name: str, content: str) -> bytes:
    """The decoded image. Raises UiImageError for a name or a content that isn't allowed."""
    suffix = PurePosixPath(name).suffix.lower()
    kind = next((kind for kind, endings in ENDINGS.items() if suffix in endings), None)
    if not _NAME_RE.fullmatch(name) or kind is None:
        raise UiImageError(NAME_RULE, "invalid")
    try:
        data = base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UiImageError("the content is not valid base64", "invalid") from exc
    if len(data) > MAX_IMAGE_BYTES:
        limit = MAX_IMAGE_BYTES // 1024 // 1024
        raise UiImageError(f"the image is over {limit} MB", "invalid")
    if not data.startswith(SIGNATURES[kind]):
        raise UiImageError(f"the file is not a {kind}, as its name says", "invalid")
    return data


def _on_branch(
    settings: Project,
    path: PurePosixPath,
    message: str,
    change: Callable[[], Mapping[str, bytes | None]],
) -> None:
    """Commit what ``change()`` says about ``path`` to the default branch, asking again when
    that moved in between. With ``git.remote`` the commit is pushed first."""
    repo, branch, remote = settings.repo_path, settings.default_branch, settings.git.remote
    if not checked_out(repo, branch):  # the design run reads the checkout
        raise UiImageError(f"{branch} is not checked out in {repo}; check it out first")
    what = f"the reference image {path.name}"

    def commit(base: str | None) -> None:
        if files := change():
            commit_files(repo, branch, files, message, base=base, remote=remote, what=what)

    commit_on(repo, branch, remote, commit, what)


def _refuse_link(repo: Path, path: Path) -> None:
    if link := symlink_in(repo, path):
        raise UiImageError(f"{link} is a symlink")


def add_ui_image(
    settings: Project,
    workspace: Path,
    name: str,
    content: str,
    about: ImageAbout,
    *,
    replace: bool = False,
) -> None:
    """Commit the base64 ``content`` as the image ``name``. A new image gets ``about``, a
    replaced one only the fields that were set. Raises UiImageError."""
    data = _checked(name, content)
    repo, path = settings.repo_path, _folder(settings) / name
    existed = False

    def change() -> Mapping[str, bytes | None]:
        nonlocal existed
        _refuse_link(repo, repo / path)
        names = _image_names(settings)
        # One file on macOS and Windows.
        same = next((n for n in names if n.casefold() == name.casefold()), None)
        existed = same is not None
        if same is not None and same != name:
            raise UiImageError(f"{same} is there already and differs only in case", "exists")
        if existed and not replace:
            raise UiImageError(f"{name} is there already", "exists")
        if not existed and len(names) >= MAX_IMAGES:
            raise UiImageError(f"there are {len(names)} images already, at most {MAX_IMAGES}")
        return {path.as_posix(): data}

    with _refusals():
        _on_branch(settings, path, ADDED.format(name), change)
    try:
        if not existed:
            _store_about(workspace, name, None)  # a removed image had this name
        if changes := about.model_dump(exclude_unset=True):
            _store_about(workspace, name, changes)
    except OSError as exc:
        raise UiImageError(f"{name} is committed, but what it shows can't be saved: {exc}") from exc


def remove_ui_image(settings: Project, workspace: Path, name: str) -> None:
    """Remove a committed image with a commit, any other from the folder."""
    repo, path = settings.repo_path, _folder(settings) / name
    with _refusals():
        _known(settings, name)
        if path.as_posix() in CommitFiles(repo, "HEAD").files():

            def change() -> Mapping[str, bytes | None]:
                there = path.as_posix() in CommitFiles(repo, "HEAD").files()
                return {path.as_posix(): None} if there else {}  # gone with a fetch

            _on_branch(settings, path, REMOVED.format(one_line(name)), change)
        else:
            _refuse_link(repo, (repo / path).parent)
            (repo / path).unlink(missing_ok=True)
        _store_about(workspace, name, None)


# --- what the user says about them ------------------------------------------------------


def _known(settings: Project, name: str) -> None:
    """Only a listed name goes on, so ``name`` can't lead out of the folder."""
    if name not in _image_names(settings):
        raise UiImageError("no such reference image", "not_found")


def describe_ui_image(
    settings: Project, workspace: Path, name: str, changes: Mapping[str, Any]
) -> None:
    """Set the given fields of ``name``'s ``ImageAbout``, without a commit."""
    with _refusals():
        _known(settings, name)
        _store_about(workspace, name, changes)


def _read_about(workspace: Path) -> dict[str, ImageAbout]:
    """The stored notes and views; what can't be read says nothing."""
    try:
        data = json.loads((workspace / ABOUT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found = {}
    for name, about in data.items() if isinstance(data, dict) else ():
        try:
            found[name] = ImageAbout.model_validate(about)
        except ValidationError:
            continue
    return found


def _store_about(workspace: Path, name: str, changes: Mapping[str, Any] | None) -> None:
    """Merge ``changes`` into what is stored for ``name``; None drops it."""
    with edit_lock(workspace):
        stored = _read_about(workspace)
        before = stored.pop(name, ImageAbout())
        if changes is not None:
            about = ImageAbout.model_validate({**before.model_dump(), **changes})
            if about != ImageAbout():
                stored[name] = about
        target = workspace / ABOUT_FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        data = {key: value.model_dump(exclude_none=True) for key, value in stored.items()}
        write_atomic(target, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def described_images(
    settings: Project, workspace: Path, images: Sequence[str]
) -> list[dict[str, str]]:
    """What the user says about ``images`` (repo-relative): ``file`` with ``note``, ``view``
    or both, for the design run. Empty when nothing is said."""
    about = _read_about(workspace)
    return [
        {"file": path, **about[name].model_dump(exclude_none=True)}
        for path, name in zip(images, _names(settings, images), strict=True)
        if name in about and about[name] != ImageAbout()
    ]
