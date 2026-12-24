"""The gates' sandbox in a run (T118): which one a project gets, and what happens when it
stops working. See ``docs/gates.md#sandbox``."""

import sys
from pathlib import Path

from spoolhq.services.gates import Bubblewrap, Sandbox, SandboxError, Unsandboxed, gate_cache
from spoolhq.services.projects import Project
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runs import Attempt, AttemptStatus

DISABLED = "gates.sandbox.enabled is false in project.yaml"
UNSUPPORTED = "SpoolHQ has no gate sandbox on this system yet, only on Linux"


def gate_sandbox(project: Project, home: Path) -> Sandbox:
    """What ``project``'s commands run in; ``home`` is the SpoolHQ home, which they never read.
    Never falls back: on Linux a missing ``bwrap`` is a problem, not a reason to go without."""
    settings = project.gates.sandbox
    if not settings.enabled:
        return Unsandboxed(DISABLED)
    if sys.platform != "linux":
        return Unsandboxed(UNSUPPORTED)
    return Bubblewrap(
        home=home,
        cache=gate_cache(project.name),
        network=frozenset(settings.network),
        write_paths=tuple(Path(path) for path in settings.write_paths),
        read_paths=tuple(Path(path) for path in settings.read_paths),
    )


def running_attempt(ctx: RunContext) -> Attempt | None:
    """The run's latest attempt while it runs; an approved one being integrated doesn't."""
    attempts = ctx.run_log.list_attempts(ctx.run.id)
    return attempts[-1] if attempts and attempts[-1].status is AttemptStatus.RUNNING else None


def sandbox_lost(ctx: RunContext, attempt: Attempt | None, exc: SandboxError) -> Ending:
    """A sandbox that broke since the check before the run pauses it, like a lost backend
    (T79): the ``interrupted`` attempt never counts, and a person has to fix it."""
    if attempt is not None:
        ctx.run_log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
    return Ending(EndKind.PAUSED, f"{exc}. Fix it, then resume")
