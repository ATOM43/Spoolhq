/** Why a project can't be deleted now, or null; the daemon refuses with the same words. */
export function deleteBlocker(work: {
  creating?: boolean;
  running: boolean;
  planning: boolean;
}): string | null {
  if (work.creating) {
    return "Wait until creating the project is finished";
  }
  if (work.running) {
    return "Cancel the run first";
  }
  return work.planning ? "Cancel planning first" : null;
}
