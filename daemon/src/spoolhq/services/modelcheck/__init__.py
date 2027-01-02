"""Test a backend and model with one tiny request, before any run depends on them (T82).

The request runs in a throwaway folder under the SpoolHQ home, never in a project, and
its outcome is one of a few fixed messages plus the model the backend says it used, so
nothing the CLI printed (which could quote a credential or a settings file) is returned.
The outcomes reuse the adapters' own classification: ``no_model``,
``ENTITLEMENT_CODES`` and Codex's ``REFUSED_CODE``.
"""

import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from spoolhq.services.agents.agent_sdk import BACKEND_NAME as SDK_NAME
from spoolhq.services.agents.backends import make_runner
from spoolhq.services.agents.claude_stream import BACKEND_NAME, ENTITLEMENT_CODES
from spoolhq.services.agents.codex_stream import REFUSED_CODE
from spoolhq.services.agents.model import (
    AgentPolicy,
    Budget,
    Outcome,
    PolicyError,
    RunResult,
    no_model,
)
from spoolhq.services.agents.runner import BackendUnavailableError
from spoolhq.services.git import GitError, run_git

CheckOutcome = Literal[
    "works", "no_model", "refused", "not_authenticated", "unavailable", "usage_limited", "no_answer"
]

PROMPT = "Reply with the single word OK. Do not use any tools."
BUDGET = Budget(max_turns=1, max_usd=None, max_tokens=None, timeout_s=90)
REFUSAL_CODES = ENTITLEMENT_CODES | {REFUSED_CODE}
"""The account can't use this model: Claude's entitlement codes and Codex's refusal."""
REPORTS_MODEL = frozenset({BACKEND_NAME, SDK_NAME})
"""Backends whose stream names the model actually used (Claude's ``init``). Codex's
events don't, so its parser only echoes the model requested."""


@dataclass(frozen=True)
class ModelCheck:
    outcome: CheckOutcome
    message: str
    model_used: str | None = None
    """What the backend reported using; None if it ran nothing or doesn't say."""


def check_model(
    backend: str,
    model: str | None,
    base_url: str | None,
    home: Path,
    effort: str | None = None,
) -> ModelCheck:
    """One minimal request through ``backend`` with ``model`` (and ``base_url``, ``effort``)."""
    if model is None:  # before anything starts a CLI
        return ModelCheck("no_model", no_model(backend))
    runner = make_runner(backend, base_url=base_url, model=model, effort=effort)
    info = runner.detect()
    if not info.usable:
        outcome: CheckOutcome = (
            "not_authenticated"
            if info.installed and not info.logged_in and info.login_problem is None
            else "unavailable"
        )
        return ModelCheck(outcome, info.reason or f"{backend} is not available")
    scratch = home / "model-test"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True) as folder:
        try:
            run_git(["init", "-q"], Path(folder)).check()  # Codex runs only in a repository
            policy = AgentPolicy.for_worktree(Path(folder), home, git_dir=Path(folder) / ".git")
            result = runner.run(
                PROMPT,
                policy,
                BUDGET,
                model=model,
                on_event=lambda event: None,
                cancel=threading.Event(),
            )
        except (BackendUnavailableError, PolicyError, GitError) as exc:
            return ModelCheck("unavailable", str(exc))
    return classify(result, backend, model, effort)


def classify(result: RunResult, backend: str, model: str, effort: str | None = None) -> ModelCheck:
    at = f" at effort {effort}" if effort else ""
    used = (result.model or None) if backend in REPORTS_MODEL else None
    if result.outcome in (Outcome.COMPLETED, Outcome.MAX_TURNS):  # the model answered
        if used is None:
            return ModelCheck(
                "works", f"{model} works{at}; {backend} doesn't say which model it used"
            )
        if used != model:
            return ModelCheck("works", f"It works, but {backend} used {used}, not {model}", used)
        return ModelCheck("works", f"{model} works{at}", used)
    code = next((c for c in sorted(REFUSAL_CODES) if f"({c})" in (result.error or "")), None)
    if code is not None:
        return ModelCheck(
            "refused",
            f"{backend} refused the model {used or model}{at} ({code}): this account can't use it",
            used,
        )
    if result.outcome is Outcome.USAGE_LIMITED:
        return ModelCheck(
            "usage_limited",
            f"The account hit its usage limit{f' with {model}{at}' if at else ''}; try again later",
            used,
        )
    return ModelCheck(
        "no_answer", f"{backend} or its endpoint did not answer with {model}{at}", used
    )
