"""The attempt cap (T71, T129): a round runs at most one attempt per review and one per gate
retry; the conflict retry, which has no counter of its own, can't go past it."""

from pathlib import Path

import pytest

from spoolhq.services.gates import GateRun
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import IntegrationResult, IntegrationStatus, RunContext
from spoolhq.services.runloop.retries import this_round
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.services.runloop.conftest import PASSING, LoopFactory, Transcripts, changing


class Conflicting:
    """An integrator that always finds a merge conflict, so the loop asks for a
    conflict retry after every approved attempt."""

    def integrate(self, ctx: RunContext) -> IntegrationResult:
        return IntegrationResult(IntegrationStatus.CONFLICT, "conflict in hello.py")


@pytest.mark.parametrize(
    ("gate_retries", "review_retries", "gates", "reviews"),
    [
        (0, 0, [PASSING], [None]),
        (1, 0, [*changing(1), PASSING], [None]),
        (3, 2, [*changing(3), PASSING], [(True, False, True), (False, True, True), None]),
    ],
    ids=["N=1", "N=2", "N=6"],
)
def test_a_budget_of_n_runs_exactly_n_attempts(
    gate_retries: int,
    review_retries: int,
    gates: list[GateRun],
    reviews: list[tuple[bool, bool, bool] | None],
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.limits.gate_retries, settings.limits.review_retries = gate_retries, review_retries
    settings.limits.max_reviews = 1 + review_retries
    save_project(settings, projects_dir=projects_dir)
    n = 1 + gate_retries + review_retries
    loop, _ = make_loop(
        [transcripts.implement() for _ in range(n + 1)],
        [
            transcripts.review("approve")
            if r is None
            else transcripts.review("changes_requested", r)
            for r in reviews
        ],
        gates=gates,
        integrator=Conflicting(),
    )
    loop.start("demo", "next")
    loop.wait("demo")

    used = {
        1: "1 review + 0 retries after gates",
        2: "1 review + 1 retry after gates",
        6: "3 reviews + 3 retries after gates",
    }[n]
    log = registry.get("demo").run_log
    run = log.get_run(1)
    assert len(log.list_attempts(run.id)) == n
    assert len(loop.agents.implementer.calls) == n  # type: ignore[attr-defined]
    assert (run.status, run.reason) == (
        RunStatus.BLOCKED,
        f"attempts used up: {n} of {n} ({used})",
    )
    assert len(this_round(log.list_attempts(run.id))) == n
