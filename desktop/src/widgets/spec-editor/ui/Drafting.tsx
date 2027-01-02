import {
  Circle,
  CircleCheck,
  CircleMinus,
  LoaderCircle,
  PencilLine,
  ScanText,
} from "lucide-react";
import type { ReactNode } from "react";

import { backendLabel } from "@/entities/agent";
import {
  DESCRIBE_STEPS,
  type ContextView,
  type DescribeJob,
} from "@/entities/project";
import { OpenSettingsLink } from "@/features/settings";
import { cn, formatElapsed, useNow } from "@/shared/lib";
import { Button, ReasonButton } from "@/shared/ui";

import { WRITING } from "../model/plan";
import { stepIndex } from "../model/steps";

type StepState = "done" | "running" | "waiting" | "skipped";
const LOOK: Record<
  StepState,
  { icon: ReactNode; label: string; tone: string }
> = {
  done: {
    icon: <CircleCheck aria-hidden />,
    label: "Done",
    tone: "text-success",
  },
  running: {
    icon: <LoaderCircle aria-hidden className="motion-safe:animate-spin" />,
    label: "Running",
    tone: "text-accent",
  },
  waiting: {
    icon: <Circle aria-hidden />,
    label: "Waiting",
    tone: "text-ink-muted",
  },
  skipped: {
    icon: <CircleMinus aria-hidden />,
    label: "Skipped",
    tone: "text-ink-muted",
  },
};

/** An existing project without a text: SpoolHQ can write it, or the user does. */
export function Offer({
  project,
  view,
  reason,
  onDescribe,
  onWrite,
}: {
  project: string;
  view: ContextView;
  /** Why a draft can't start now. */
  reason: string | null;
  onDescribe: () => void;
  onWrite: () => void;
}) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg border bg-surface-sunken p-4 text-sm">
      <p>
        SpoolHQ can describe what this project does today, from its code.
        Nothing in it is run or changed.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <ReasonButton reason={reason} onClick={onDescribe}>
          <ScanText aria-hidden />
          Describe it from the code
        </ReasonButton>
        <Button variant="outline" onClick={onWrite}>
          <PencilLine aria-hidden />
          Write it myself
        </Button>
        <OpenSettingsLink reason={reason} project={project} />
      </div>
      <p className="text-ink-muted">
        Uses the planner's model
        <span className="block font-mono text-xs break-all">
          {backendLabel(view.planner_backend).title} ·{" "}
          {view.planner_model ?? "its default model"}
          {view.planner_effort ? ` · ${view.planner_effort}` : ""}
        </span>
      </p>
    </div>
  );
}

/** The job's three steps, its time and Cancel. */
export function Working({
  job,
  cancelling,
  onCancel,
}: {
  job: DescribeJob;
  cancelling: boolean;
  onCancel: () => void;
}) {
  const now = useNow(true);
  const current = stepIndex(job);
  const stateOf = (step: DescribeJob["step"], index: number): StepState =>
    job.skipped.includes(step)
      ? "skipped"
      : index < current
        ? "done"
        : index === current
          ? "running"
          : "waiting";
  return (
    <div className="flex flex-col gap-3 rounded-lg border bg-surface-sunken p-4 text-sm">
      <div className="flex items-center gap-3">
        <p className="flex-1 font-medium">{WRITING}</p>
        <span className="font-mono text-ink-muted">
          <span className="sr-only">Elapsed </span>
          {formatElapsed(now - new Date(job.started_at).getTime())}
        </span>
        <ReasonButton
          variant="outline"
          size="sm"
          reason={cancelling ? "Waiting until the agent has stopped" : null}
          onClick={onCancel}
        >
          {cancelling ? "Cancelling…" : "Cancel"}
        </ReasonButton>
      </div>
      <ol aria-label="Steps" className="flex flex-col gap-1.5">
        {DESCRIBE_STEPS.map(([step, title], index) => {
          const state = stateOf(step, index);
          const look = LOOK[state];
          return (
            <li
              key={step}
              aria-current={state === "running" ? "step" : undefined}
              className="flex items-center gap-2 [&_svg]:size-4"
            >
              <span className={look.tone}>{look.icon}</span>
              <span
                className={cn(
                  "flex-1",
                  state !== "running" && state !== "done" && "text-ink-muted",
                )}
              >
                {title}
              </span>
              <span className={cn("text-xs", look.tone)}>{look.label}</span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
