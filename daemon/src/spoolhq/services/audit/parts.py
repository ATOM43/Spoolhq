"""The audit itself: each part in turn. One that fails never stops the others."""

import logging
import time
from collections.abc import Callable, Iterator
from typing import Any

from spoolhq.services.audit.commands import (
    measure_coverage,
    measure_install,
    measure_lint,
    measure_tests,
)
from spoolhq.services.audit.cycles import measure_cycles
from spoolhq.services.audit.files import measure_files
from spoolhq.services.audit.look import Failed, Look, Measured, NotMeasured, Stopped
from spoolhq.services.audit.model import PARTS, Finding, Part, PartName, Report, in_order
from spoolhq.services.audit.reading import carried, measure_read
from spoolhq.services.audit.secrets import measure_secrets
from spoolhq.services.gates import SandboxError, redact
from spoolhq.services.git import GitError
from spoolhq.services.projects.confirmed import visible

logger = logging.getLogger(__name__)

REDACTED = "[redacted: secret]"
MEASURES: dict[PartName, Callable[[Look], Measured]] = {
    "files": measure_files,
    "secrets": measure_secrets,
    "cycles": measure_cycles,
    "install": measure_install,
    "lint": measure_lint,
    "tests": measure_tests,
    "coverage": measure_coverage,
    "read": measure_read,
}


def _measure(look: Look, name: PartName) -> tuple[Part, list[Finding]]:
    start = time.monotonic()
    part: dict[str, Any] = {"state": "measured"}
    findings: list[Finding] = []
    try:
        found = MEASURES[name](look)
        findings = list(found.findings)
        part |= {"numbers": found.numbers, **found.part}
    except Stopped:
        raise
    except NotMeasured as exc:
        part = {"state": "not_measured", "reason": str(exc)}
    except (Failed, SandboxError, GitError, OSError) as exc:
        part = {"state": "failed", "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001 - its text may hold what the part read
        logger.error("an audit part failed", extra={"part": name, "error": type(exc).__name__})
        part = {"state": "failed", "reason": f"unexpected error ({type(exc).__name__})"}
    look.check_cancel()
    return Part(name=name, seconds=round(time.monotonic() - start, 2), **part), findings


def audit(
    look: Look, on_part: Callable[[PartName, Part | None], None], now: Callable[[], str]
) -> Report:
    """Measure every part; ``on_part`` hears of each before it (None) and after it. It
    has no number yet. Raises Stopped on a cancel."""
    started_at = now()
    for name in PARTS:
        look.check_cancel()
        on_part(name, None)
        part, found = _measure(look, name)
        look.done[name] = part
        look.found += found
        on_part(name, part)
    if look.done["read"].state != "measured":
        look.found += carried(look).values()
    kept, left_out = in_order(look.found)
    report = Report(
        number=0,
        commit=look.commit,
        started_at=started_at,
        ended_at=now(),
        parts=list(look.done.values()),
        findings=kept,
        left_out=left_out,
        target=look.target or (look.before.target if look.before else None),
        wish=look.reading.wish if look.reading else None,
    )
    return _clean(look, report)


def _strings(data: Any) -> Iterator[str]:
    if isinstance(data, str):
        yield data
    elif isinstance(data, dict):
        for key, value in data.items():
            yield key
            yield from _strings(value)
    elif isinstance(data, list | tuple):
        for value in data:
            yield from _strings(value)


def _clean(look: Look, report: Report) -> Report:
    """``report`` without a secret that a path or a test's name has in it, and with every
    character that can't be seen written out. A "secret" that is the name of a file or a folder
    here isn't one."""
    data = report.model_dump()
    everything = "\n".join(_strings(data))
    paths = {file.path for file in look.files}
    hits = sorted(
        (value for value in look.secrets if value in everything), key=lambda v: (-len(v), v)
    )
    hits = [v for v in hits if not any(f"{path}/".startswith(f"{v}/") for path in paths)]

    def text(value: str) -> str:
        for hit in hits:
            value = value.replace(hit, REDACTED)
        return visible(redact(value))

    def walk(value: Any) -> Any:
        if isinstance(value, str):
            return text(value)
        if isinstance(value, dict):
            return {text(key): walk(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [walk(item) for item in value]
        return value

    return Report.model_validate(walk(data))
