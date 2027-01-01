import type { Schemas } from "@/shared/api";

/** A brief describes a feature or reports a bug. */
export type BriefKind = Schemas["FeatureView"]["kind"];

/** The kind by the id's letter, as the daemon has it (`core/ids.py`). */
export const kindOf = (id: string): BriefKind =>
  id.startsWith("B") ? "bug" : "feature";
