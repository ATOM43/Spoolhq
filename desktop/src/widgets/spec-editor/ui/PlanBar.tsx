import { CircleX, LoaderCircle, RotateCw, Sparkles } from "lucide-react";

import type { ProjectDetail } from "@/entities/project";
import { OpenSettingsLink } from "@/features/settings";
import { Button, ReasonButton } from "@/shared/ui";

/** Generate plan for the first plan, else New work; while the planner runs also the way to its
 * panel. */
export function PlanButton({
  project,
  planning,
  blocker,
  pending,
  onGenerate,
  onNewWork,
  onViewPlan,
}: {
  project: ProjectDetail;
  planning: boolean;
  blocker: string | null;
  pending: boolean;
  onGenerate: () => void;
  onNewWork: () => void;
  onViewPlan: () => void;
}) {
  return (
    <>
      {planning ? (
        <span className="flex items-center gap-2 text-sm">
          <LoaderCircle
            aria-hidden
            className="size-4 animate-spin text-accent"
          />
          Planning…
          <Button variant="link" size="sm" onClick={onViewPlan}>
            View
          </Button>
        </span>
      ) : null}
      {!project.first_plan ? (
        <Button onClick={onNewWork}>
          <Sparkles aria-hidden />
          New work
        </Button>
      ) : planning ? null : (
        <>
          <ReasonButton
            reason={pending ? "Starting the planner…" : blocker}
            onClick={onGenerate}
          >
            <Sparkles aria-hidden />
            Generate plan
          </ReasonButton>
          <OpenSettingsLink
            reason={pending ? null : blocker}
            project={project.name}
          />
        </>
      )}
    </>
  );
}

/** The red bar under the toolbar when planning failed or couldn't start. */
export function PlanFailure({
  project,
  feature,
  reason,
  blocker,
  onRetry,
}: {
  project: string;
  /** What was to be planned; null for the whole product. */
  feature: string | null;
  reason: string;
  blocker: string | null;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex items-center gap-2 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm"
    >
      <CircleX aria-hidden className="size-4 shrink-0 text-danger" />
      <span className="min-w-0 flex-1 break-words">
        {feature === null ? "Planning" : `Planning ${feature}`} failed: {reason}
      </span>
      <ReasonButton
        variant="outline"
        size="sm"
        reason={blocker}
        onClick={onRetry}
      >
        <RotateCw aria-hidden />
        Retry
      </ReasonButton>
      <OpenSettingsLink reason={blocker} project={project} />
    </div>
  );
}
