import { useState, type ReactNode } from "react";

import { useProject } from "@/entities/project";
import { ConfirmDialog } from "@/shared/ui";

/** Ask before a run starts while the test command is known to fail; `dialog` must be shown.
 * The daemon doesn't refuse such a run. */
export function useStartCheck(project: string): {
  ask: (start: () => void) => void;
  dialog: ReactNode;
} {
  const fails = useProject(project).data?.commands_check?.some(
    ({ gate }) => gate === "test",
  );
  const [waiting, setWaiting] = useState<{ start: () => void } | null>(null);
  const close = () => {
    setWaiting(null);
  };
  return {
    ask: (start) => {
      if (fails) {
        setWaiting({ start });
      } else {
        start();
      }
    },
    dialog: (
      <ConfirmDialog
        open={waiting !== null}
        title="The tests failed at the last check. Start anyway?"
        consequence="Tickets can't pass until the test command does."
        action="Start anyway"
        keep="Not now"
        onConfirm={() => {
          close();
          waiting?.start();
        }}
        onCancel={close}
      />
    ),
  };
}
