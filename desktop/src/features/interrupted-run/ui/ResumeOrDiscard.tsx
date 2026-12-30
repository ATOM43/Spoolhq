import { RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";

import { useConfirmBlocker } from "@/entities/project";
import { ConfirmDialog, ReasonButton } from "@/shared/ui";

import { useInterruptedRun } from "../model/actions";

/** **Resume** and **Discard** for an interrupted run, with an error under them. */
export function ResumeOrDiscard({
  project,
  runId,
  ticket,
  offline = null,
}: {
  project: string;
  runId: number;
  ticket: string;
  /** Why both are disabled (the daemon is gone), or null. */
  offline?: string | null;
}) {
  const action = useInterruptedRun(project, runId, ticket);
  const unconfirmed = useConfirmBlocker(project);
  const [confirming, setConfirming] = useState(false);
  const reason =
    offline ?? (action.isPending ? "Waiting for the daemon to answer" : null);
  return (
    <div className="flex flex-col gap-1">
      <div className="flex gap-2">
        <ReasonButton
          size="sm"
          reason={unconfirmed ?? reason}
          onClick={() => {
            action.mutate("resume");
          }}
        >
          <RotateCcw aria-hidden />
          Resume
        </ReasonButton>
        <ReasonButton
          size="sm"
          variant="outline"
          reason={reason}
          onClick={() => {
            setConfirming(true);
          }}
        >
          <Trash2 aria-hidden />
          Discard
        </ReasonButton>
      </div>
      {action.error ? (
        <p role="alert" className="text-sm text-danger">
          {action.error.message}
        </p>
      ) : null}
      <ConfirmDialog
        open={confirming}
        title={`Discard ${ticket}'s interrupted run?`}
        consequence="Its worktree is removed and the ticket returns to Ready. Finished attempts stay in git, and the ticket's history says how to get them back; work that isn't committed is lost."
        action="Discard run"
        destructive
        onCancel={() => {
          setConfirming(false);
        }}
        onConfirm={() => {
          setConfirming(false);
          action.mutate("discard");
        }}
      />
    </div>
  );
}
