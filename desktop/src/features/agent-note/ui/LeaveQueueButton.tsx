import { ListX } from "lucide-react";

import { ReasonButton, showToast } from "@/shared/ui";

import { useLeaveQueue } from "../model/several";

/** A queued ticket stays blocked and waits for you again. */
export function LeaveQueueButton({
  project,
  ticketId,
}: {
  project: string;
  ticketId: string;
}) {
  const leave = useLeaveQueue(project);
  return (
    <ReasonButton
      variant="outline"
      size="sm"
      reason={leave.isPending ? "Waiting for the daemon to answer" : null}
      onClick={(event) => {
        event.stopPropagation(); // a ticket's row opens it
        leave.mutate(ticketId, {
          onError: (error) => {
            showToast(
              `Couldn't take ${ticketId} out: ${error.message}`,
              "error",
            );
          },
        });
      }}
    >
      <ListX aria-hidden />
      Take out of the queue
    </ReasonButton>
  );
}
