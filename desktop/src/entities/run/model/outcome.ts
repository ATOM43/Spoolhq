const RUN_OUTCOMES: Record<string, string> = {
  running: "Running",
  paused: "Paused",
  awaiting_approval: "Needs approval",
  done: "Merged",
  blocked: "Blocked",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
};

/** A run's status as the words the app shows. Only a ticket's run merges something. */
export const runOutcome = (status: string, kind = "ticket"): string =>
  (kind === "ticket" ? null : OTHER_OUTCOMES[status]) ??
  RUN_OUTCOMES[status] ??
  status;

const OTHER_OUTCOMES: Record<string, string> = {
  done: "Done",
  blocked: "Failed",
};

/** What a run that belongs to no ticket did; null for a ticket's run. */
export const runName = (kind: string): string | null =>
  kind === "ticket" ? null : (RUN_NAMES[kind] ?? kind);

const RUN_NAMES: Record<string, string> = {
  plan: "Plan from the spec",
  draft: "Ticket drafts",
  describe: "CONTEXT.md from the code",
};
