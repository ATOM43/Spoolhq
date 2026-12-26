import type { Schemas } from "@/shared/api";

/** The resolver sent the work back with a note (T129): it changed nothing of the ticket.
 * The text is `SENT_BACK` in the daemon's `runloop/resolutions.py`. */
export const sentBack = (found: Schemas["ResolutionView"]): boolean =>
  found.status === "applied" && found.changes[0]?.what === "work sent back";
