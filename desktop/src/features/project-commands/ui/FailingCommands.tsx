import { TriangleAlert } from "lucide-react";

import { useProject, useProjectBlocker } from "@/entities/project";
import { useCurrentRun } from "@/entities/run";
import { Button, ReasonButton } from "@/shared/ui";

import {
  useCommandsCheck,
  useStartCommandsCheck,
  useStopCommandsCheck,
} from "../model/check";
import { CheckOutput } from "./CheckOutput";

const FAILED = {
  failed: ["failed", "it does"],
  timed_out: ["timed out", "it passes"],
  error: ["couldn't start", "it passes"],
} as const;

/** The amber bar of a project whose stack commands failed on their own, at their last check. */
export function FailingCommands({
  project,
  onOpenSettings,
}: {
  project: string;
  /** Null on the Settings tab, where the fields already are. */
  onOpenSettings: (() => void) | null;
}) {
  const failed = useProject(project).data?.commands_check ?? [];
  if (failed.length === 0) {
    return null;
  }
  return (
    <section
      aria-label="Commands that fail"
      className="flex flex-wrap items-start gap-x-3 gap-y-1 bg-warning/10 px-6 py-2 text-sm"
    >
      <TriangleAlert
        aria-hidden
        className="mt-0.5 size-4 shrink-0 text-warning"
      />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {failed.map(({ gate, command, status, output }) => (
          <div key={gate}>
            <p className="wrap-anywhere">
              <code className="font-mono">{command}</code> {FAILED[status][0]}{" "}
              before any change. Tickets can't pass until {FAILED[status][1]}.
            </p>
            <CheckOutput of={gate} output={output} />
          </div>
        ))}
      </div>
      <CheckAgain project={project} />
      {onOpenSettings ? (
        <Button
          variant="link"
          size="sm"
          className="px-0"
          onClick={onOpenSettings}
        >
          Open Settings
        </Button>
      ) : null}
    </section>
  );
}

function CheckAgain({ project }: { project: string }) {
  const check = useCommandsCheck(project).data;
  const start = useStartCommandsCheck(project);
  const stop = useStopCommandsCheck(project);
  const blocker = useProjectBlocker(project);
  const active = useCurrentRun(project).data?.active === true;
  const error = start.error?.message ?? stop.error?.message;
  const problem = error ?? (check?.state === "failed" ? check.message : null);
  return (
    <>
      {check?.state === "running" ? (
        <ReasonButton
          variant="outline"
          size="sm"
          reason={stop.isPending ? "Stopping the check…" : null}
          onClick={() => {
            stop.mutate();
          }}
        >
          Checking… Stop
        </ReasonButton>
      ) : (
        <ReasonButton
          variant="outline"
          size="sm"
          reason={
            blocker ??
            (active ? "Wait until the run is finished" : null) ??
            (start.isPending ? "Starting the check…" : null)
          }
          onClick={() => {
            start.mutate(null);
          }}
        >
          Check again
        </ReasonButton>
      )}
      {problem ? (
        <p role="alert" className="w-full wrap-anywhere text-danger">
          Couldn't check them: {problem}
        </p>
      ) : null}
    </>
  );
}
