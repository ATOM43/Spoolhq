import { FolderGit2, Info, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { ProjectDetail } from "@/entities/project";
import { Button, ReasonButton } from "@/shared/ui";

import { useDismissStayed } from "../model/api";
import { MovePlanDialog } from "./MovePlanDialog";

/** Under the header: why the plan is only on this machine although the user had chosen the
 * repository, until it is moved or this is dismissed. */
export function StayedLine({
  project,
  plan,
  onGone,
}: {
  project: string;
  plan: ProjectDetail["plan"];
  /** The line is gone and had the focus. */
  onGone: () => void;
}) {
  const dismiss = useDismissStayed(project);
  // The dialog stays until its move is over, also when the project was read again before.
  const [asking, setAsking] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  // An open move and a plan that is gone have their own bars.
  const reason = plan.open_move || plan.gone ? null : plan.stayed;
  const shown = Boolean(reason) || asking;
  const was = useRef(shown);
  useEffect(() => {
    if (was.current && !shown && document.activeElement === document.body) {
      onGone();
    }
    was.current = shown;
  }, [shown, onGone]);
  if (!shown) {
    return null;
  }
  return (
    <section
      aria-label="Why the plan is on this machine"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 bg-accent/10 px-6 py-2 text-sm"
    >
      <Info aria-hidden className="size-4 shrink-0 text-accent" />
      <div className="min-w-60 flex-1">
        <p className="wrap-anywhere whitespace-pre-line">
          The plan is only on this machine{reason ? `: ${reason}` : "."}
        </p>
        {dismiss.isError ? (
          <p role="alert" className="wrap-anywhere text-danger">
            Couldn't dismiss this: {dismiss.error.message}
          </p>
        ) : null}
      </div>
      <Button
        ref={trigger}
        variant="outline"
        size="sm"
        onClick={() => {
          setAsking(true);
        }}
      >
        <FolderGit2 aria-hidden />
        Move it into the repository…
      </Button>
      <ReasonButton
        variant="ghost"
        size="icon-sm"
        aria-label="Dismiss why the plan is on this machine"
        reason={dismiss.isPending ? "Dismissing…" : null}
        onClick={() => {
          dismiss.mutate();
        }}
      >
        <X aria-hidden />
      </ReasonButton>
      {asking ? (
        <MovePlanDialog
          project={project}
          to="repository"
          returnFocus={trigger}
          onClose={() => {
            setAsking(false);
          }}
        />
      ) : null}
    </section>
  );
}
