import {
  CircleCheck,
  CircleDashed,
  CircleMinus,
  CircleX,
  LoaderCircle,
} from "lucide-react";

import { cn } from "@/shared/lib";

import { stepsOf, type StepState } from "../model/transcript";

const LOOK: Record<StepState, { icon: typeof CircleCheck; className: string }> =
  {
    pending: { icon: CircleDashed, className: "text-ink-muted" },
    running: {
      icon: LoaderCircle,
      className: "text-accent [&_svg]:motion-safe:animate-spin",
    },
    passed: { icon: CircleCheck, className: "text-success" },
    failed: { icon: CircleX, className: "text-danger" },
    skipped: { icon: CircleMinus, className: "text-ink-muted opacity-60" },
  };

/** The steps of a run, each icon + label: Worktree → … → Integrate for a ticket's. */
export function StepIndicator({
  kind,
  states,
}: {
  /** The run's kind, which decides its steps. */
  kind: string;
  states: Record<string, StepState>;
}) {
  const steps = stepsOf(kind);
  return (
    <ol
      aria-label="Steps"
      className="flex flex-wrap items-center gap-1 text-sm"
    >
      {steps.map(([step, label], index) => {
        const state = states[step] ?? "pending";
        const { icon: Icon, className } = LOOK[state];
        return (
          <li
            key={step}
            data-state={state}
            className={cn(
              "flex items-center gap-1",
              className,
              state === "running" && "font-medium motion-safe:animate-pulse",
            )}
          >
            <Icon aria-hidden className="size-4" />
            {label}
            <span className="sr-only">: {state}</span>
            {/* After its step, so a wrapped line never starts with one. */}
            {index < steps.length - 1 ? (
              <span aria-hidden className="mx-1 h-px w-4 bg-border" />
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
