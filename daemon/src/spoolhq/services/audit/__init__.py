"""The audit: what is wrong with a repository.

``audit`` looks at one commit, in a detached worktree that the caller made, one part after the
other (``parts.py`` and the modules it names). All but the last measure and judge nothing. In
the last one an agent reads the worst files (``reading.py``), which ``pick.py`` picks, and
``answer.py`` checks what it says. ``model.py`` has the report and its findings, ``store.py``
keeps the last ten in the run data, never in the repository, ``compare.py`` says what changed
since the one before, and ``choice.py`` has what the user decided. The daemon's job is
``runloop/auditing.py``. See ``docs/audit.md``.
"""

from spoolhq.services.audit.choice import (
    Choice,
    ChoiceError,
    choice_data,
    read_choice,
    save_choice,
    take_all,
)
from spoolhq.services.audit.compare import Comparison, NumberChange, compare
from spoolhq.services.audit.look import Look, NotMeasured, Reading, Stopped
from spoolhq.services.audit.model import (
    KINDS,
    PARTS,
    Count,
    Finding,
    Kind,
    Part,
    PartName,
    Report,
    Target,
)
from spoolhq.services.audit.parts import audit
from spoolhq.services.audit.store import last_reports, save_report
from spoolhq.services.audit.text import without_secrets

__all__ = [
    "Choice",
    "ChoiceError",
    "NotMeasured",
    "Reading",
    "Target",
    "choice_data",
    "read_choice",
    "save_choice",
    "take_all",
    "without_secrets",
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
