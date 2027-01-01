import { useMutation } from "@tanstack/react-query";

import { ReasonButton } from "@/shared/ui";

import { cancelJob } from "../model/api";

/** Ends the check of the commands, the last step of opening existing code; the project stays. */
export function SkipCheck({ job }: { job: string }) {
  const skip = useMutation({ mutationFn: cancelJob });
  return (
    <ReasonButton
      type="button"
      variant="outline"
      reason={skip.isPending ? "Stopping the check…" : null}
      onClick={() => {
        skip.mutate(job);
      }}
    >
      Skip the check
    </ReasonButton>
  );
}
