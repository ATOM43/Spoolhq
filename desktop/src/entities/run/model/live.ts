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
