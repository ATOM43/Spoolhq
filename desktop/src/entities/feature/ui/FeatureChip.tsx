import { Bug } from "lucide-react";

import { kindOf } from "../model/kind";

/** A brief's id, which opens its brief. */
export function FeatureChip({
  id,
  onOpen,
}: {
  id: string;
  onOpen: (id: string) => void;
}) {
  return (
    <button
      type="button"
      aria-label={`Open the brief of ${id}`}
      onClick={() => {
        onOpen(id);
      }}
      className="inline-flex items-center gap-1 rounded-sm border border-transparent bg-accent/10 px-1.5 py-0.5 font-mono text-xs text-accent outline-none hover:border-accent focus-visible:ring-[3px] focus-visible:ring-accent/50"
    >
      {kindOf(id) === "bug" ? <Bug aria-hidden className="size-3" /> : null}
      {id}
    </button>
  );
}
