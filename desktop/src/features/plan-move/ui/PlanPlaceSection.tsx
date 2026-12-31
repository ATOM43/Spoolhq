import { FolderGit2, HardDrive, RotateCw } from "lucide-react";
import { useRef, useState } from "react";

import {
  FINISH_MOVE_FIRST,
  useProject,
  type ProjectDetail,
} from "@/entities/project";
import { Button, ReasonButton } from "@/shared/ui";

import { useMovePreview, type Place } from "../model/api";
import { MovePlanDialog } from "./MovePlanDialog";

/** Settings tab: where the plan is, and moving it to the other place. */
export function PlanPlaceSection({ project }: { project: string }) {
  const detail = useProject(project).data;
  return detail ? <Section project={detail} /> : null;
}

function Section({ project }: { project: ProjectDetail }) {
  const { place, open_move, gone } = project.plan;
  const onMachine = place === "machine";
  const to: Place = onMachine ? "repository" : "machine";
  const preview = useMovePreview(project.name, to, {
    enabled: open_move === null,
  });
  // The direction is kept: the place changes while the dialog is still open.
  const [asking, setAsking] = useState<Place | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const Icon = onMachine ? HardDrive : FolderGit2;
  const branch = project.default_branch ? ` on ${project.default_branch}` : "";
  const reason =
    open_move !== null
      ? FINISH_MOVE_FIRST
      : preview.isPending
        ? "Checking…"
        : preview.isError
          ? "Couldn't check whether the plan can move"
          : preview.data.problem;
  return (
    <section
      aria-labelledby="plan-place-heading"
      tabIndex={-1} // takes the focus after a move
      className="flex flex-col items-start gap-3 border-t pt-6 outline-none"
    >
      <h2 id="plan-place-heading" className="text-lg font-semibold">
        Where the plan is
      </h2>
      <div className="flex flex-col gap-1 text-sm">
        <p className="flex items-center gap-2 font-medium">
          <Icon aria-hidden className="size-4 shrink-0" />
          {onMachine
            ? "On this machine"
            : `In the repository, in .spoolhq/${branch}`}
        </p>
        <p className="text-ink-muted">
          {onMachine
            ? "Only this machine has the tickets, the spec and the settings."
            : gone
              ? "It is no longer there: someone moved it out."
              : "Everyone who can read the repository can read the tickets, the spec and the shared settings."}
        </p>
      </div>
      {preview.isError ? (
        <div role="alert" className="flex flex-col items-start gap-2 text-sm">
          <p className="text-danger">{preview.error.message}</p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void preview.refetch()}
          >
            <RotateCw aria-hidden />
            Try again
          </Button>
        </div>
      ) : null}
      <ReasonButton
        ref={trigger}
        variant="outline"
        reason={reason}
        onClick={() => {
          setAsking(to);
        }}
      >
        {onMachine ? <FolderGit2 aria-hidden /> : <HardDrive aria-hidden />}
        {onMachine ? "Move into the repository…" : "Move to this machine…"}
      </ReasonButton>
      {asking ? (
        <MovePlanDialog
          project={project.name}
          to={asking}
          returnFocus={trigger}
          onClose={() => {
            setAsking(null);
          }}
        />
      ) : null}
    </section>
  );
}
