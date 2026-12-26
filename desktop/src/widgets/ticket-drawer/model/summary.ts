import {
  followUpCount,
  gateLabel,
  isFollowUp,
  replacesDecision,
  type GatesReport,
  type ReviewReport,
} from "@/entities/run";
import type { TicketAttempt, TicketDetail } from "@/entities/ticket";

/** The latest run's last attempt, which the blocked reason is about. */
export function lastAttempt(
  detail: TicketDetail | undefined,
): TicketAttempt | null {
  const runId = detail?.run?.id;
  const ofRun = (detail?.attempts ?? []).filter((a) => a.run_id === runId);
  return ofRun.at(-1) ?? null;
}

/** "Attempt 3: gates failed after 2 retries", for the note dialog and Why it needs you. */
export function attemptSummary(
  detail: TicketDetail | undefined,
): string | null {
  const reason = detail?.run?.reason;
  if (!reason) {
    return null;
  }
  const attempt = lastAttempt(detail);
  return attempt ? `Attempt ${String(attempt.number)}: ${reason}` : reason;
}

export type CheckTone = "passed" | "failed" | "waiting" | "pending" | "none";

/** "Gates: 2 of 3 passed · test failed"; skipped gates (not set) don't count, and one that
 * wasn't checked is named apart: it neither passed nor failed. No
 * report yet means pending while the attempt runs, and not run once it has ended.
 * `neverStarted`: the attempt failed before its agent could start. */
export function gatesLine(
  report: GatesReport | null,
  running: boolean,
  neverStarted = false,
): {
  tone: CheckTone;
  text: string;
} {
  if (neverStarted && (report === null || report.stopped)) {
    return { tone: "none", text: "Gates: not run (the agent never started)" };
  }
  if (report === null) {
    return running
      ? { tone: "pending", text: "Gates: waiting for the result" }
      : { tone: "none", text: "Gates: not run" };
  }
  if (report.stopped) {
    return { tone: "none", text: "Gates: not run (the agent stopped early)" };
  }
  const unchecked = report.results
    .filter((r) => r.state === "not_checked")
    .map((r) => `${gateLabel(r.name)} not checked`);
  const ran = report.results.filter(
    (r) => r.state !== "skipped" && r.state !== "not_checked",
  );
  const passed = ran.filter((r) => r.state === "passed").length;
  const failed = ran
    .filter((r) => r.state !== "passed")
    .map(
      (r) =>
        `${gateLabel(r.name)} ${r.state === "timed_out" ? "timed out" : "failed"}`,
    );
  return {
    tone:
      failed.length > 0
        ? "failed"
        : passed === 0 && unchecked.length > 0
          ? "none"
          : "passed",
    text: [
      `Gates: ${String(passed)} of ${String(ran.length)} passed`,
      ...failed,
      ...unchecked,
    ].join(" · "),
  };
}

const VERDICT = {
  approved: { tone: "passed", label: "approved" },
  changes_requested: { tone: "failed", label: "changes requested" },
  needs_human: { tone: "waiting", label: "needs a person" },
} as const;

/** "Review: changes requested · 4 of 5 met · 1 product problem · 2 follow-ups". */
export function reviewLine(
  report: ReviewReport | null,
  running: boolean,
): {
  tone: CheckTone;
  text: string;
} {
  if (report === null) {
    return running
      ? { tone: "pending", text: "Review: waiting for the result" }
      : { tone: "none", text: "Review: not run" };
  }
  if (report.verdict == null) {
    return { tone: "none", text: "Review: stopped early" };
  }
  const found = report.product_problems ?? [];
  const replaced = [...new Set(found.map(replacesDecision))].filter(Boolean);
  const problems = found.filter(
    (problem) => !isFollowUp(problem) && !replacesDecision(problem),
  );
  const followUps = found.filter(isFollowUp).length;
  // Items nobody could verify are all that is wrong: that is no failure.
  const unverified =
    report.verdict === "changes_requested" &&
    report.scope_findings.length === 0 &&
    problems.every((problem) => problem.covered_by) &&
    report.items.some((item) => item.result === "not_checked") &&
    report.items.every((item) => item.result !== "not_met");
  const { tone, label } = unverified
    ? ({ tone: "waiting", label: "some items not verified" } as const)
    : VERDICT[report.verdict];
  const met = report.items.filter((item) => item.result === "met").length;
  return {
    tone,
    text: [
      `Review: ${label}`,
      `${String(met)} of ${String(report.items.length)} met`,
      ...(problems.length > 0
        ? [
            `${String(problems.length)} product problem${problems.length === 1 ? "" : "s"}`,
          ]
        : []),
      ...replaced.map((label) => label?.replace("Replaces", "replaces")),
      ...(followUps > 0 ? [followUpCount(followUps)] : []),
    ].join(" · "),
  };
}
