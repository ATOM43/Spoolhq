"""``review()``: one independent, read-only agent run that checks a ticket's diff.

The reviewer reports results, evidence, scope findings and product problems; the
verdict is computed here in code (``verdict.py``). Each attempt is a fresh run with a
fresh prompt. Invalid output is retried once with the validation errors (never the previous
output); a second invalid answer becomes ``needs_human``. Run outcomes other than
``completed`` are passed through for the run loop (T13) to handle.
"""

import threading
from pathlib import Path
from typing import Any

from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    Budget,
    Outcome,
    RunResult,
    reads_with_shell,
)
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.context import (
    escape_closing_tag,
    product_blocks,
    product_vars,
    render_template,
    spec_block,
    ui_block,
)
from spoolhq.services.review.diff import trim_diff
from spoolhq.services.review.model import BugProofView, GateCheck, ReviewInputs, ReviewResult
from spoolhq.services.review.verdict import (
    InvalidReview,
    check_review,
    compute_verdict,
    parse_review,
)

REVIEWER_TEMPLATE = "reviewer.md.j2"
BUG_TESTS_MAX = 20
"""The most failing tests of a bug proof that are named."""
DEFAULT_BUDGET = Budget(max_turns=60, max_usd=None, max_tokens=None, timeout_s=1_800)


def _ignore(_event: AgentEvent) -> None:
    pass


def _gate_marks(check: GateCheck | None) -> dict[str, Any]:
    """The prompt's ``gate`` for an item the gates checked, or its ``partial`` for one they
    checked in part: which assertions they proved, by which case or gate, and which are left."""

    def esc(value: str) -> str:
        return escape_closing_tag(" ".join(value.split()), "done_when")

    if check is None:
        return {"gate": None, "partial": None}
    said = esc(check.describe())
    if not check.partial:
        return {"gate": said, "partial": None}
    proved = [
        {
            "text": esc(a.text),
            "cases": ", ".join(f'"{esc(name)}"' for name in a.cases),
            "gates": ", ".join(esc(gate) for gate in a.gates),
        }
        for a in check.assertions
        if a.cases or a.gates
    ]
    left = [esc(a.text) for a in check.assertions if not (a.cases or a.gates)]
    return {"gate": None, "partial": {"gate": said, "proved": proved, "left": left}}


def _bug_proof_vars(proof: BugProofView | None) -> dict[str, Any] | None:
    if proof is None:
        return None
    tag = "bug_proof"
    return {
        "status": proof.status,
        "reason": escape_closing_tag(proof.reason, tag),
        "tests": [escape_closing_tag(name, tag) for name in proof.tests[:BUG_TESTS_MAX]],
        "more": max(len(proof.tests) - BUG_TESTS_MAX, 0),
        "output": escape_closing_tag(proof.output, tag),
        "run_note": escape_closing_tag(proof.run_note, tag) if proof.run_note else None,
    }


def render_review_prompt(
    inputs: ReviewInputs,
    diff: str,
    *,
    previous_errors: list[str] | None = None,
    override_dir: Path | None = None,
    shell_reads: bool = False,
) -> str:
    """The reviewer's prompt; every untrusted value is escaped for its own block.
    ``shell_reads``: the backend reads files only through shell commands (Codex)."""
    product = product_blocks(inputs.product, inputs.ticket_id) if inputs.product else None
    names = ("plan", "related_tickets", "progress_log", "decisions", "repo_decisions", "code_map")
    variables: dict[str, Any] = {
        "product": product,
        "product_names": [name for name in names if product and product[name]],
        "shell_reads": shell_reads,
        "items": [
            {
                "index": index,
                "text": escape_closing_tag(text, "done_when"),
                **_gate_marks(inputs.gate_checked.get(index)),
            }
            for index, text in enumerate(inputs.done_when, start=1)
        ],
        "previous_errors": previous_errors or None,
        "coverage_report": inputs.coverage_report,
        "existing_setup": inputs.existing_setup,
        "spoolhq_files": inputs.spoolhq_files,
        "off_limits": inputs.off_limits,
        "asked_before": product_vars(inputs.asked_before, "asked_before"),
        "spec": spec_block(inputs.spec, f"{inputs.title}\n{inputs.body}"),
        "feature": spec_block(inputs.feature, f"{inputs.title}\n{inputs.body}", "feature"),
        "ui_spec": ui_block(inputs.ui),
        "markers": inputs.markers,
        "bug_proof": _bug_proof_vars(inputs.bug_proof),
        "page_notes": [escape_closing_tag(note, "page_notes") for note in inputs.page_notes],
        "ticket": {
            name: escape_closing_tag(value, "ticket")
            for name, value in (
                ("id", inputs.ticket_id),
                ("title", inputs.title),
                ("body", inputs.body),
            )
        },
        "gates": [
            {
                "name": escape_closing_tag(gate.name, "gates"),
                "command": escape_closing_tag(gate.command, "gates"),
                "status": escape_closing_tag(gate.status, "gates"),
            }
            for gate in inputs.gate_summary
        ],
        "changed_files": [escape_closing_tag(f, "changed_files") for f in inputs.changed_files],
        "diff": escape_closing_tag(diff, "diff"),
    }
    text, _ = render_template(REVIEWER_TEMPLATE, variables, override_dir=override_dir)
    return text


def review(
    inputs: ReviewInputs,
    runner: AgentRunner,
    *,
    home: Path,
    budget: Budget | None = None,
    model: str | None = None,
    override_dir: Path | None = None,
    on_event: EventCallback | None = None,
    on_raw: RawCallback | None = None,
    cancel: threading.Event,
) -> ReviewResult:
    """Review ``inputs`` with a read-only agent in ``inputs.worktree``.

    ``home`` is the SpoolHQ home (denied to the agent); ``override_dir`` the workspace's
    ``prompts/`` folder. Raises ValueError if the ticket has no "Done when" items, and
    whatever ``runner.run`` raises before the agent starts.
    """
    if not inputs.done_when:
        raise ValueError(f"ticket {inputs.ticket_id} has no 'Done when' items to review")
    policy = AgentPolicy.read_only_for(inputs.worktree, home)
    diff, trimmed = trim_diff(inputs.diff, inputs.test_paths)
    results: list[RunResult] = []
    errors: list[list[str]] = []

    def finish(**fields: Any) -> ReviewResult:
        costs = [r.cost_micro_usd for r in results if r.cost_micro_usd is not None]
        return ReviewResult(
            run_outcome=results[-1].outcome,
            attempts=len(results),
            invalid_errors=tuple(
                f"attempt {number}: {error}"
                for number, attempt in enumerate(errors, start=1)
                for error in attempt
            ),
            diff_trimmed=trimmed,
            input_tokens=sum(r.input_tokens for r in results),
            output_tokens=sum(r.output_tokens for r in results),
            cache_read_tokens=sum(r.cache_read_tokens for r in results),
            cost_micro_usd=sum(costs) if costs else None,
            reset_at=results[-1].reset_at,
            errored=results[-1].errored,
            **fields,
        )

    final: list[str] = []

    def capture(message: dict[str, Any]) -> None:
        # The result's full final text; RunResult.summary keeps only its end.
        if message.get("type") == "result" and isinstance(message.get("result"), str):
            final.append(message["result"])
        if on_raw is not None:
            on_raw(message)

    for _attempt in range(2):
        final.clear()
        prompt = render_review_prompt(
            inputs,
            diff,
            previous_errors=errors[-1] if errors else None,
            override_dir=override_dir,
            shell_reads=reads_with_shell(runner.name),
        )
        result = runner.run(
            prompt,
            policy,
            budget or DEFAULT_BUDGET,
            model=model,
            on_event=on_event or _ignore,
            on_raw=capture,
            cancel=cancel,
        )
        results.append(result)
        if result.outcome is not Outcome.COMPLETED:
            return finish(verdict=None, items=(), summary=result.error or "")
        try:
            parsed = parse_review(final[-1] if final else result.summary, len(inputs.done_when))
        except InvalidReview as exc:
            errors.append(exc.errors)
            continue
        checked = check_review(inputs, parsed)
        verdict, rule = compute_verdict(
            checked.items, checked.scope_findings, checked.product_problems
        )
        return finish(
            verdict=verdict,
            rule=rule,
            items=checked.items,
            scope_findings=checked.scope_findings,
            product_problems=checked.product_problems,
            ignored=checked.ignored,
            summary="",
        )

    flat = "; ".join(error for attempt in errors for error in attempt)
    return finish(
        verdict="needs_human",
        rule="the reviewer's answer could not be read twice, so a person decides",
        items=(),
        summary=f"reviewer returned invalid output twice: {flat}",
    )
