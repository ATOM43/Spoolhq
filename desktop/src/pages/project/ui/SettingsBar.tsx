import { CircleX, HardDrive, RotateCw } from "lucide-react";
import { useRef, useState } from "react";

import {
  FINISH_MOVE_FIRST,
  settingsErrorLine,
  type ProjectDetail,
} from "@/entities/project";
import { MovePlanDialog } from "@/features/plan-move";
import { Button, CopyButton, ReasonButton } from "@/shared/ui";

/** The red bar under the header while `project.yaml` doesn't load. */
export function SettingsBar({
  project,
  reloading,
  onReload,
  onOpenSettings,
}: {
  project: ProjectDetail;
  reloading: boolean;
  onReload: () => void;
  /** The Settings tab, where the agents can be fixed. */
  onOpenSettings: () => void;
}) {
  const problem = project.settings_error;
  if (!problem) {
    return null;
  }
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 bg-danger/10 px-6 py-2 text-sm"
    >
      <CircleX aria-hidden className="size-4 shrink-0 text-danger" />
      <span className="font-medium text-danger">
        {project.plan.gone
          ? "The plan is no longer in the repository. Someone moved it out."
          : settingsErrorLine(project)}
      </span>
      <span className="flex min-w-0 items-center gap-1 text-ink-muted">
        <code className="truncate font-mono text-xs">{problem.file}</code>
        <CopyButton text={problem.file} label="Copy settings file path" />
      </span>
      <Button
        variant="link"
        size="sm"
        className="ml-auto"
        onClick={onOpenSettings}
      >
        Open Settings tab
      </Button>
      {project.plan.gone ? <KeepCopy project={project} /> : null}
      <Button
        variant="outline"
        size="sm"
        disabled={reloading}
        onClick={onReload}
      >
        <RotateCw aria-hidden className={reloading ? "animate-spin" : ""} />
        Reload
      </Button>
    </div>
  );
}

/** Brings back a plan that someone else moved out, to this machine. */
function KeepCopy({ project }: { project: ProjectDetail }) {
  const [asking, setAsking] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <>
      <ReasonButton
        ref={trigger}
        size="sm"
        reason={project.plan.open_move ? FINISH_MOVE_FIRST : null}
        onClick={() => {
          setAsking(true);
        }}
      >
        <HardDrive aria-hidden />
        Keep a copy on this machine…
      </ReasonButton>
      {asking ? (
        <MovePlanDialog
          project={project.name}
          to="machine"
          returnFocus={trigger}
          onClose={() => {
            setAsking(false);
          }}
        />
      ) : null}
    </>
  );
}
