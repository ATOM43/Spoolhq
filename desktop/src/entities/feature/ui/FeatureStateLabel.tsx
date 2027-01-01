import { CircleCheck, CircleDot, FilePen } from "lucide-react";

import type { Feature } from "../model/queries";

const LOOK = {
  draft: { icon: <FilePen />, label: "Draft", tone: "text-ink-muted" },
  open: { icon: <CircleDot />, label: "In progress", tone: "text-accent" },
  done: { icon: <CircleCheck />, label: "Done", tone: "text-success" },
} as const;

export function FeatureStateLabel({
  feature: { kind, state },
}: {
  feature: Pick<Feature, "kind" | "state">;
}) {
  const { icon, label, tone } = LOOK[state];
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-xs [&_svg]:size-3.5 ${tone}`}
    >
      <span aria-hidden>{icon}</span>
      {kind === "bug" && state === "done" ? "Fixed" : label}
    </span>
  );
}
