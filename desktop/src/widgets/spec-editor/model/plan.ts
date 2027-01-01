import type { ProjectDetail } from "@/entities/project";

import type { SaveState } from "./autosave";

/** Why nothing can be edited, imported or planned while `CONTEXT.md` is drafted. */
export const WRITING = "SpoolHQ is writing this text";

/** Why Generate plan can't start now, or null. */
export function planBlocker(
  project: ProjectDetail,
  spec: string,
  save: SaveState,
): string | null {
  if (project.setup_refusal) {
    return project.setup_refusal;
  }
  // The daemon knows the starter text that a new project gets; `missing` is it or a blank one.
  const starter = save === "saved" && project.context?.state === "missing";
  if (spec.trim() === "" || starter) {
    return "Write at least an objective first";
  }
  if (project.draft > 0) {
    return "A draft plan exists: review and approve it in the Tickets tab";
  }
  return saveBlocker(save);
}

/** Why something that uses the saved text can't start now, or null. */
export function saveBlocker(save: SaveState): string | null {
  if (save === "conflict") {
    return "Choose Reload or Keep mine first: CONTEXT.md changed on disk";
  }
  if (save !== "saved") {
    return "Save the spec first: press Ctrl+S or wait a second";
  }
  return null;
}

/** Why the saved text can't be planned now, as a whole and as a feature's background. */
export interface SpecBlockers {
  everything: string | null;
  feature: string | null;
}
