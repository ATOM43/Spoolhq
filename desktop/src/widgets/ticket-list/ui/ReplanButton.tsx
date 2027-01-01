import { RefreshCw } from "lucide-react";
import { useState } from "react";

import { useGeneratePlan } from "@/entities/plan";
import { ConfirmDialog, ReasonButton, showToast } from "@/shared/ui";

/** Plan the drafts' feature again, or the whole product, after saying what gets replaced. */
export function ReplanButton({
  project,
  feature,
  planning,
  blocker,
}: {
  project: string;
  /** Null: the whole product. */
  feature: string | null;
  planning: boolean;
  blocker: string | null;
}) {
  const [asking, setAsking] = useState(false);
  const generate = useGeneratePlan(project);
  return (
    <>
      <ReasonButton
        variant="outline"
        reason={
          planning
            ? "Planner is running"
            : generate.isPending
              ? "Starting the planner…"
              : blocker
        }
        onClick={() => {
          setAsking(true);
        }}
      >
        <RefreshCw aria-hidden />
        Re-plan
      </ReasonButton>
      <ConfirmDialog
        open={asking}
        title={
          feature === null ? "Re-plan from the spec?" : `Plan ${feature} again?`
        }
        consequence={
          feature === null
            ? "The planner drafts tickets again. Draft tickets you haven't edited are replaced; edited and approved tickets are kept."
            : `The planner reads the brief of ${feature} again. The draft tickets of ${feature} that you haven't edited are replaced; edited and approved tickets are kept.`
        }
        action="Re-plan"
        onCancel={() => {
          setAsking(false);
        }}
        onConfirm={() => {
          setAsking(false);
          generate.mutate(feature, {
            onError: (error) => {
              showToast(
                `Couldn't start the planner: ${error.message}`,
                "error",
              );
            },
          });
        }}
      />
    </>
  );
}
