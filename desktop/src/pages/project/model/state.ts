import { PLAN_GONE, type ProjectDetail } from "@/entities/project";
import { isInterrupted, isRunLive, type CurrentRun } from "@/entities/run";
import { formatTokens, formatUsage as formatProjectUsage } from "@/shared/lib";

export type Tab = "spec" | "tickets" | "run" | "settings";

/** A text drafted from the code is there, and nothing uses it before the user confirms it. */
const CONFIRM_TEXT = "Confirm the text in the Spec tab";

/** One row of the screens spec's section 8 table: what the header offers, and where a
 * project opens. */
export type PanelState =
  | {
      kind: "ready";
      next: string;
      /** "T20 finished. 3 tickets are ready.", after one ticket ran alone. */
      after: string | null;
      tab: Tab;
    }
  | {
      kind: "running";
      /** "Run all · T20", "T20 only": whether one ticket or the plan runs. */
      what: string;
      ticket: string;
      attempt: number;
      /** "3 of 14 merged", for Run all. */
      progress: string | null;
      tab: Tab;
    }
  | { kind: "paused"; ticket: string; reason: string | null; tab: Tab }
  | {
      kind: "paused_limit";
      ticket: string;
      reason: string | null;
      resumesAt: string | null;
      tab: Tab;
    }
  | {
      kind: "interrupted";
      ticket: string;
      runId: number;
      reason: string | null;
      tab: Tab;
    }
  | {
      kind: "idle";
      reason: string;
      /** Tickets that wait to be unblocked: Run all can start with them. */
      queued: boolean;
      tab: Tab;
    };

const time = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** What the run works through, as the header says it. */
function whatRuns(ticket: string, mode: CurrentRun["mode"]): string {
  switch (mode) {
    case "all":
      return `Run all · ${ticket}`;
    case "queue":
      return `Unblock queue · ${ticket}`;
    case "next":
    case "ticket":
      return `${ticket} only`;
    default:
      return `Running ${ticket}`; // a run from before the mode was recorded
  }
}

/** Why the run stopped after one ticket while others are ready. */
function afterOne(
  project: ProjectDetail,
  current: CurrentRun | undefined,
): string | null {
  const run = current?.run;
  const alone = current?.mode === "next" || current?.mode === "ticket";
  if (run?.status !== "done" || !alone || project.ready === 0) {
    return null;
  }
  const ready =
    project.ready === 1
      ? "1 ticket is ready"
      : `${String(project.ready)} tickets are ready`;
  return `${run.ticket_id} finished. ${ready}.`;
}

/** Why nothing runs, as the disabled Run next tooltip says it. */
function idleReason(project: ProjectDetail): string {
  const idle = project.idle;
  const first = idle?.ticket_ids[0] ?? "";
  switch (idle?.code) {
    case undefined:
      return project.context?.state === "unconfirmed"
        ? CONFIRM_TEXT
        : !project.has_spec
          ? "Write a spec first"
          : project.first_plan
            ? "Generate a plan first"
            : "Add new work first";
    case "all_done":
      return "All tickets done";
    case "plan_not_approved":
      return "Approve the plan first";
    case "running":
      return "A run is already going";
    case "blocked":
      return `${first} is blocked — open it to unblock`;
    case "awaiting_approval":
      return `${first} needs approval — open it to review`;
    case "waiting":
      return `${idle.message} — finish those first`;
    case "invalid_plan":
      return `The plan has a problem: ${idle.message}`;
    case "no_commands":
      return idle.message;
  }
}

/** Why nothing can start while the project's settings don't load. */
export const fixFirst = (project: ProjectDetail) =>
  project.plan.gone ? PLAN_GONE : "Fix project.yaml first";

export function panelState(
  project: ProjectDetail,
  current: CurrentRun | undefined,
  /** The planner is drafting tickets: only a reason when nothing could run anyway. */
  planning = false,
): PanelState {
  if (project.settings_error) {
    return {
      kind: "idle",
      reason: fixFirst(project),
      queued: false,
      tab: "spec",
    };
  }
  const run = current?.run;
  if (run && isRunLive(current)) {
    if (run.status === "paused") {
      return run.reset_at
        ? {
            kind: "paused_limit",
            ticket: run.ticket_id,
            reason: run.reason,
            resumesAt: time(run.reset_at),
            tab: "run",
          }
        : {
            kind: "paused",
            ticket: run.ticket_id,
            reason: run.reason,
            tab: "run",
          };
    }
    return {
      kind: "running",
      what: whatRuns(run.ticket_id, current.mode),
      ticket: run.ticket_id,
      attempt: current.attempts,
      progress:
        current.mode === "all"
          ? `${String(project.done)} of ${String(project.total)} merged`
          : null,
      tab: "run",
    };
  }
  if (run && isInterrupted(run, project.run_step)) {
    return {
      kind: "interrupted",
      ticket: run.ticket_id,
      runId: run.id,
      reason: run.reason,
      tab: "run",
    };
  }
  if (project.next_ticket) {
    return {
      kind: "ready",
      next: project.next_ticket,
      after: afterOne(project, current),
      tab: "tickets",
    };
  }
  const queued = project.unblock_queued > 0;
  if (planning) {
    return {
      kind: "idle",
      reason: "Planner is running",
      queued,
      tab: "tickets",
    };
  }
  const reason = idleReason(project);
  return {
    kind: "idle",
    reason,
    queued,
    tab: project.total === 0 ? "spec" : "tickets",
  };
}

/** The current run's usage: "182k tokens", or "$0.84" when the backend reports a cost. */
export function formatUsage(current: CurrentRun | undefined): string | null {
  if (!current?.run) {
    return null;
  }
  const tokens = current.input_tokens + current.output_tokens;
  return current.cost_micro_usd != null
    ? `$${(current.cost_micro_usd / 1_000_000).toFixed(2)}`
    : formatTokens(tokens);
}

/** Header row 2: what to do next, by the project's state (screens spec, section 8), or
 * the progress once the plan is approved. */
export function guidance(project: ProjectDetail, state: PanelState): string {
  if (project.settings_error) {
    return project.plan.gone
      ? PLAN_GONE
      : "Settings invalid · fix project.yaml, then Reload";
  }
  if (state.kind === "idle" && state.reason === "Planner is running") {
    return "Planning · the planner is drafting tickets";
  }
  if (project.total === 0) {
    if (project.context?.state === "unconfirmed") {
      return CONFIRM_TEXT;
    }
    return !project.has_spec
      ? "No spec yet · write the spec first"
      : project.first_plan
        ? "No plan yet · write the spec, then generate a plan"
        : "No tickets yet · describe new work";
  }
  if (project.draft > 0) {
    return `Draft · ${String(project.total)} tickets · ${String(project.remaining_h)} h`;
  }
  return [
    `${String(project.done)} of ${String(project.total)} done`,
    project.remaining_h > 0 ? `${String(project.remaining_h)} h left` : null,
    formatProjectUsage(project.usage?.tokens ?? 0, project.usage?.cost_usd),
  ]
    .filter(Boolean)
    .join(" · ");
}
