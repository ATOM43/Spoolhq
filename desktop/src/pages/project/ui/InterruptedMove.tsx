import { RotateCw, TriangleAlert } from "lucide-react";

import type { ProjectDetail } from "@/entities/project";
import { useMovePlan } from "@/features/plan-move";
import { ReasonButton } from "@/shared/ui";

/** The amber bar at the top of a project whose plan is half moved. */
export function InterruptedMove({
  project,
  to,
}: {
  project: string;
  /** Where the move was going, or null: none is open. */
  to: ProjectDetail["plan"]["open_move"];
}) {
  const move = useMovePlan(project);
  if (to === null && !move.isPending) {
    return null;
  }
  return (
    <section
      aria-label="Interrupted move of the plan"
      className="flex flex-col gap-2 bg-warning/10 px-6 py-3 text-sm"
    >
      <div className="flex items-center gap-3">
        <TriangleAlert aria-hidden className="size-4 shrink-0 text-warning" />
        <p className="min-w-0 flex-1 font-medium">
          Moving the plan was interrupted. Nothing of this project runs until it
          is finished.
        </p>
        <ReasonButton
          size="sm"
          reason={move.isPending ? "Moving the plan…" : null}
          onClick={() => {
            if (to !== null) {
              move.mutate(to);
            }
          }}
        >
          <RotateCw
            aria-hidden
            className={move.isPending ? "animate-spin" : ""}
          />
          Move again
        </ReasonButton>
      </div>
      {move.error ? (
        <p role="alert" className="break-words text-danger">
          {move.error.message}
        </p>
      ) : null}
    </section>
  );
}
