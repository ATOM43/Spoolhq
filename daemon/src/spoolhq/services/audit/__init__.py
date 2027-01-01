"""The audit: what is wrong with a repository, as far as code can measure it. No model is asked
and nothing is judged.

``audit`` looks at one commit, in a detached worktree that the caller made, and measures eight
parts, one after the other (``parts.py`` and the modules it names). ``model.py`` has the
report and its findings, ``store.py`` keeps the last ten in the run data, never in the
repository, and ``compare.py`` says what changed since the one before. The daemon's job is
``runloop/auditing.py``. See ``docs/audit.md``.
"""

from spoolhq.services.audit.compare import Comparison, NumberChange, compare
from spoolhq.services.audit.look import Look, Stopped
from spoolhq.services.audit.model import (
    KINDS,
    PARTS,
    Count,
    Finding,
    Kind,
    Part,
    PartName,
    Report,
)
from spoolhq.services.audit.parts import audit
from spoolhq.services.audit.store import last_reports, save_report

__all__ = [
    "KINDS",
    "PARTS",
    "Comparison",
    "Count",
    "Finding",
    "Kind",
    "Look",
    "NumberChange",
    "Part",
    "PartName",
    "Report",
    "Stopped",
    "audit",
    "compare",
    "last_reports",
    "save_report",
]
