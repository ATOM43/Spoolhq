import type { CurrentRun } from "./queries";

/**
 * Whether the project's run is still going: the daemon's `active` and the run's own
 * status must agree. The run loop clears `active` after the run's last event, with no
 * event of its own, so the refetch that event triggers can still see `active` beside a
 * run that has ended; the status changes inside that event, so it decides (T85).
 */
export function isRunLive(current: CurrentRun | undefined): boolean {
  const status = current?.run?.status;
  return (
    current?.active === true && (status === "running" || status === "paused")
  );
}

/**
 * Whether the planner is drafting tickets: both answers must agree, and one still
 * loading (undefined) leaves the other to decide (T85). The plan's state (`GET …/plan`)
 * tells the planner from the second plan run that approving starts, which writes the
 * acceptance cases and blocks nothing. The run's status changes inside the planner's
 * last event, while `planning` lasts until its thread exits, just after that event.
 */
export function isPlannerRunning(
  current: CurrentRun | undefined,
  planState: string | undefined,
): boolean {
  const run = current?.run;
  const byRun =
    current === undefined
      ? undefined
      : run?.kind === "plan" && run.status === "running";
  const byPlan = planState === undefined ? undefined : planState === "planning";
  return (byRun ?? byPlan ?? false) && (byPlan ?? true);
}
