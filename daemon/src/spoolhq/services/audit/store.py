"""The reports of a project: ``<run data>/.spoolhq/audit/<number>.json``. Never in the
repository, because a report says where the security holes are."""

from pathlib import Path

from spoolhq.services.audit.model import Report
from spoolhq.services.projects.yaml_io import write_atomic

AUDIT_DIR = ".spoolhq/audit"
KEPT = 10


def _numbers(folder: Path) -> list[int]:
    """Newest first."""
    names = (path.stem for path in folder.glob("*.json")) if folder.is_dir() else ()
    return sorted((int(name) for name in names if name.isdecimal()), reverse=True)


def save_report(run_data: Path, report: Report) -> Report:
    """Keep ``report`` under the next number, and the newest ten."""
    folder = run_data / AUDIT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    numbers = _numbers(folder)
    saved = report.model_copy(update={"number": max(numbers, default=0) + 1})
    write_atomic(folder / f"{saved.number}.json", saved.model_dump_json(indent=1) + "\n")
    for old in numbers[KEPT - 1 :]:
        (folder / f"{old}.json").unlink(missing_ok=True)
    return saved


def last_reports(run_data: Path) -> list[Report]:
    """The last report and the one before it, newest first; one that can't be read is none."""
    folder, found = run_data / AUDIT_DIR, []
    for number in _numbers(folder):
        try:
            found.append(Report.model_validate_json((folder / f"{number}.json").read_bytes()))
        except (OSError, ValueError):
            continue
        if len(found) == 2:
            break
    return found
