import type { BriefKind } from "@/entities/feature";
import { useUiReferences } from "@/entities/plan";

/** Why work can't be planned now, and where the user can change that. */
export interface WorkBlocker {
  reason: string;
  /** The link's words, like "Open Spec"; null where the user is there already. */
  link: string | null;
  go: () => void;
  /** It is changed in the Tickets tab. */
  inTickets?: boolean;
  /** Only the app can know it: the daemon would plan. */
  appOnly?: boolean;
}

export const OFF =
  "The UI spec is turned off in project.yaml, so no agent would see them";

/** Why no screenshot can be added now, or null. Those of a bug go to the planner itself, so
 * the UI spec doesn't matter for them. */
export function useShotsBlocker(
  project: string,
  kind: BriefKind,
): string | null {
  const references = useUiReferences(project);
  return references.isPending
    ? "Loading the images…"
    : references.isError
      ? `Couldn't read the images: ${references.error.message}`
      : references.data.enabled || kind === "bug"
        ? null
        : OFF;
}
