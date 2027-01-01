"""``UI.md`` and its record as they were before a feature's design run, so that discarding the
feature can put them back.

``.spoolhq/ui-before.json`` holds the feature's id and both texts. What is kept is SpoolHQ's own
or approved: the user's changes in the draft of another plan stop the design run. The paths are
fixed names in the run data, and no link is followed.
"""

import hashlib
import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from spoolhq.services.planner.model import PlannerError
from spoolhq.services.planner.ui_claims import RECORD_FILE, UI_SPEC_FILE, read_record
from spoolhq.services.planner.ui_present import read_work
from spoolhq.services.projects.yaml_io import write_atomic

logger = logging.getLogger(__name__)

BEFORE_FILE = ".spoolhq/ui-before.json"


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def link_problem(run_data: Path, paths: Iterable[Path]) -> str | None:
    """What to say when one of ``paths`` or a folder they are in is a link."""
    paths = list(paths)
    for path in dict.fromkeys([*(path.parent for path in paths), *paths]):
        if path != run_data and _is_link(path):
            name = path.relative_to(run_data).as_posix()
            return f"{name} is a link, which SpoolHQ doesn't follow. Remove it first"
    return None


def _made_for(record: object) -> str | None:
    work = read_work(record)
    return work.feature if work else None


# --- keeping aside ----------------------------------------------------------------------


def check_no_links(run_data: Path) -> None:
    """Raises PlannerError when a file of the UI draft is a link."""
    names = (UI_SPEC_FILE, RECORD_FILE, BEFORE_FILE)
    if problem := link_problem(run_data, [run_data / name for name in names]):
        raise PlannerError(problem)


def _text(path: Path) -> str | None:
    """Every byte of it, line endings included; None without the file."""
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def keep_aside(run_data: Path, feature_id: str) -> None:
    """Keep both files as they are, before the feature's design run writes them. What was kept
    first stays, unless another plan's design run has written them since. Raises PlannerError and
    OSError."""
    check_no_links(run_data)
    path = run_data / BEFORE_FILE
    present, kept = read_record(run_data), _read_kept(path)
    if _made_for(present) == feature_id:
        return
    if not present and kept is not None and kept.feature == feature_id:
        return
    try:
        draft = _text(run_data / UI_SPEC_FILE)
    except UnicodeDecodeError as exc:
        raise PlannerError(f"cannot keep {UI_SPEC_FILE}: it is not UTF-8 text") from exc
    try:
        record = _text(run_data / RECORD_FILE)
    except UnicodeDecodeError:  # damaged, so it records nothing
        record = None
    data = {"feature": feature_id, UI_SPEC_FILE: draft, RECORD_FILE: record}
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps(data, indent=2) + "\n")


def drop_kept(run_data: Path) -> None:
    """After an approval or a plan of the whole product there is nothing to put back. A file that
    can't be removed is ignored: the next feature's design run replaces it."""
    path = run_data / BEFORE_FILE
    try:
        if not _is_link(path.parent):
            path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("cannot remove the kept UI draft", extra={"error": str(exc)})


# --- putting back -----------------------------------------------------------------------


@dataclass(frozen=True)
class PutBack:
    """What discarding a feature does with the UI draft; all empty when that isn't its own."""

    writes: Mapping[Path, str] = field(default_factory=dict)
    gone: tuple[Path, ...] = ()
    edited: bool = False
    """The user changed the feature's ``UI.md``."""


@dataclass(frozen=True)
class _Kept:
    feature: str
    texts: Mapping[str, str | None]

    @property
    def made_for(self) -> str | None:
        """The feature whose draft it holds."""
        try:
            return _made_for(json.loads(self.texts[RECORD_FILE] or "null"))
        except ValueError:
            return None


def _read_kept(path: Path) -> _Kept | None:
    """None without the file, and for one that isn't as SpoolHQ writes it."""
    try:
        data = json.loads(path.read_bytes())
        texts = {name: data[name] for name in (UI_SPEC_FILE, RECORD_FILE)}
        for text in (data["feature"], *texts.values()):
            if text is not None:
                text.encode("utf-8")  # no half of a surrogate pair, which no file can hold
        return _Kept(data["feature"], texts)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _is_edited(draft: Path, record: Mapping[str, object]) -> bool:
    """Not as SpoolHQ wrote it: neither the record's draft nor, when the design run was cut off
    between its two writes, the one that it replaces."""
    try:
        data = draft.read_bytes()
    except FileNotFoundError:
        return False
    except OSError:  # nobody knows
        return True
    known = [record.get(key) for key in ("draft", "replaces", "approved")]
    return bool(data.strip()) and hashlib.sha256(data).hexdigest() not in known


def put_back(run_data: Path, feature_id: str) -> PutBack:
    """What discarding the feature writes and removes, for ``replace_all``. A link is never read:
    it stands in ``gone``, where the caller's check refuses it."""
    draft, record, before = (run_data / n for n in (UI_SPEC_FILE, RECORD_FILE, BEFORE_FILE))
    if link_problem(run_data, [record, before]):
        return PutBack(gone=(record, before))
    kept, present = _read_kept(before), read_record(run_data)
    if _made_for(present) != feature_id:
        # Another feature's that holds this one's draft goes too, or discarding that one would
        # bring it back.
        own = kept is not None and feature_id in (kept.feature, kept.made_for)
        return PutBack(gone=(before,) if own else ())
    texts = kept.texts if kept is not None and kept.feature == feature_id else {}
    old = {path: texts.get(name) for path, name in ((draft, UI_SPEC_FILE), (record, RECORD_FILE))}
    return PutBack(
        writes={path: text for path, text in old.items() if text is not None},
        gone=(*(path for path, text in old.items() if text is None), before),
        edited=not _is_link(draft) and _is_edited(draft, present),
    )
