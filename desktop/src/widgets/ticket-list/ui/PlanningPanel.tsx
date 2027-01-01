import {
  ChevronDown,
  ChevronRight,
  Circle,
  CircleCheck,
  CircleMinus,
  CircleX,
  LoaderCircle,
  RotateCw,
  Square,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import {
  isPlanning,
  planFailure,
  useCancelPlan,
  useGeneratePlan,
  type Plan,
} from "@/entities/plan";
import type { ProjectDetail } from "@/entities/project";
import { useRunEvents, type RunEvent } from "@/entities/run";
import { BlockerLink, type WorkBlocker } from "@/features/new-work";
import { OpenSettingsLink, useStartBlocker } from "@/features/settings";
import { cn, useNow } from "@/shared/lib";
import { Button, ConfirmDialog, ReasonButton, showToast } from "@/shared/ui";

import {
  clock,
  latestActivity,
  planSteps,
  secondsAgo,
  type PlanStep,
  type PlanStepState,
} from "../model/planning";
import { UiSpecLink, UiSpecView } from "./UiSpecView";

const QUIET_MS = 60_000;
const LOOK: Record<
  PlanStepState,
  { icon: ReactNode; label: string; tone: string }
> = {
  pending: {
    icon: <Circle aria-hidden />,
    label: "Waiting",
    tone: "text-ink-muted",
  },
  running: {
    icon: <LoaderCircle aria-hidden className="motion-safe:animate-spin" />,
    label: "Running",
    tone: "text-accent",
  },
  passed: {
    icon: <CircleCheck aria-hidden />,
    label: "Done",
    tone: "text-success",
  },
  failed: {
    icon: <CircleX aria-hidden />,
    label: "Failed",
    tone: "text-danger",
  },
  skipped: {
    icon: <CircleMinus aria-hidden />,
    label: "Skipped",
    tone: "text-ink-muted",
  },
};

/** The failed plan runs the user dismissed, kept while the app runs. */
const dismissed = new Set<string>();

type PlanRun = NonNullable<Plan["run"]>;

/**
 * Above the ticket list while the planner works, and after it failed. It follows the
 * plan's own run, never the project's current run, which may be a ticket's.
 */
export function PlanningPanel({
  project,
  plan,
  hasTickets,
  blockerFor,
  onOpenUiSpec,
}: {
  project: ProjectDetail;
  plan: Plan;
  hasTickets: boolean;
  /** Why a feature can't be planned now, as far as the app knows. */
  blockerFor: (id: string | null) => WorkBlocker | null;
  onOpenUiSpec: () => void;
}) {
  const run = plan.run;
  const planning = isPlanning(plan);
  const watched = useRef<number | null>(null);
  useEffect(() => {
    if (planning) {
      watched.current = run?.id ?? null;
    } else if (run && watched.current === run.id) {
      watched.current = null;
      if (run.status === "cancelled") {
        showToast("Planning cancelled");
      }
    }
  }, [planning, run]);

  if (run && planning) {
    return (
      <Running
        key={run.id}
        project={project}
        run={run}
        hasTickets={hasTickets}
        onOpenUiSpec={onOpenUiSpec}
      />
    );
  }
  const failure = planFailure(plan);
  return run && failure !== null ? (
    <PlanFailed
      key={run.id}
      project={project.name}
      // With the time: a new project with a deleted one's name counts from 1 again.
      runKey={`${String(run.id)}/${run.started_at}`}
      feature={run.feature}
      blocker={run.feature === null ? null : blockerFor(run.feature)}
      reason={failure}
      onOpenUiSpec={onOpenUiSpec}
    />
  ) : null;
}

/** The time since `since`, counting; alone in its component, so nothing else re-renders. */
function Elapsed({ since }: { since: string }) {
  const now = useNow(true);
  return <>{clock(now - Date.parse(since))}</>;
}

function Running({
  project,
  run,
  hasTickets,
  onOpenUiSpec,
}: {
  project: ProjectDetail;
  run: PlanRun;
  hasTickets: boolean;
  onOpenUiSpec: () => void;
}) {
  const [open, setOpen] = useState(!hasTickets);
  const { events, query } = useRunEvents({
    project: project.name,
    runId: run.id,
    startAttempt: run.attempt,
    since: 0,
    live: true,
  });
  const steps = useMemo(() => planSteps(events), [events]);
  const current = steps.find((step) => step.state === "running");
  const shown = open || !hasTickets;

  return (
    <section
      aria-label="Planning"
      className="flex flex-col gap-4 rounded-lg border border-accent/30 bg-accent/10 p-4 text-sm"
    >
      <div className="flex flex-wrap items-center gap-2">
        <LoaderCircle
          aria-hidden
          className="size-4 text-accent motion-safe:animate-spin"
        />
        <h3 className="font-semibold">Planning</h3>
        {!shown && current ? (
          <span>
            · {current.label}
            {current.note ? `: ${current.note}` : ""}
          </span>
        ) : null}
        <span className="text-ink-muted tabular-nums">
          · <Elapsed since={run.started_at} />
        </span>
        {/* The only part a screen reader hears by itself: a change of step. */}
        <span role="status" className="sr-only">
          {current ? `Planning: ${current.label}` : ""}
        </span>
        <span className="ml-auto flex items-center gap-2">
          {hasTickets ? (
            <Button
              variant="ghost"
              size="sm"
              aria-expanded={shown}
              onClick={() => {
                setOpen(!open);
              }}
            >
              {shown ? (
                <ChevronDown aria-hidden />
              ) : (
                <ChevronRight aria-hidden />
              )}
              Details
            </Button>
          ) : null}
          <CancelPlanning project={project.name} />
        </span>
      </div>
      {!shown ? null : query.isPending ? (
        <p className="text-ink-muted">Loading the planner's steps…</p>
      ) : query.isError ? (
        <div role="alert" className="flex flex-col items-start gap-2">
          <p className="text-danger">
            Couldn't load the planner's steps: {query.error.message}
          </p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void query.refetch()}
          >
            <RotateCw aria-hidden />
            Retry
          </Button>
        </div>
      ) : (
        <Details
          project={project}
          steps={steps}
          events={events}
          current={current}
          onOpenUiSpec={onOpenUiSpec}
        />
      )}
    </section>
  );
}

function CancelPlanning({ project }: { project: string }) {
  const cancel = useCancelPlan(project);
  const [asking, setAsking] = useState(false);
  // Until the run ends and takes the panel with it.
  const cancelling = cancel.isPending || cancel.isSuccess;
  return (
    <>
      <Button
        variant="outline"
        size="sm"
        disabled={cancelling}
        onClick={() => {
          setAsking(true);
        }}
      >
        <Square aria-hidden />
        {cancelling ? "Cancelling…" : "Cancel planning"}
      </Button>
      <ConfirmDialog
        open={asking}
        title="Cancel planning?"
        consequence="Your tickets stay as they are. A finished UI spec is kept."
        action="Cancel planning"
        destructive
        onCancel={() => {
          setAsking(false);
        }}
        onConfirm={() => {
          setAsking(false);
          cancel.mutate(undefined, {
            onError: (error) => {
              showToast(`Couldn't cancel planning: ${error.message}`, "error");
            },
          });
        }}
      />
    </>
  );
}

function StepTime({ step }: { step: PlanStep }) {
  if (step.startedAt === null) {
    return null;
  }
  return (
    <span className="text-ink-muted tabular-nums">
      {step.endedAt === null ? (
        <Elapsed since={step.startedAt} />
      ) : (
        clock(Date.parse(step.endedAt) - Date.parse(step.startedAt))
      )}
    </span>
  );
}

function Details({
  project,
  steps,
  events,
  current,
  onOpenUiSpec,
}: {
  project: ProjectDetail;
  steps: readonly PlanStep[];
  events: readonly RunEvent[];
  current: PlanStep | undefined;
  onOpenUiSpec: () => void;
}) {
  const uiSpec = steps.find((step) => step.name === "ui_spec");
  const readable = uiSpec?.state === "passed" || uiSpec?.reused != null;
  return (
    <>
      <ol aria-label="Planning steps" className="flex flex-col gap-1">
        {steps.map((step) => {
          const look = LOOK[step.state];
          return (
            <li
              key={step.name}
              data-step={step.name}
              data-state={step.state}
              className="flex flex-wrap items-center gap-x-3"
            >
              <span
                className={cn(
                  "flex items-center gap-1.5 [&_svg]:size-4",
                  look.tone,
                )}
              >
                {look.icon}
                {look.label}
              </span>
              <span>{step.label}</span>
              {step.reused ? (
                <span className="text-ink-muted">{step.reused}</span>
              ) : null}
              {step.note ? (
                <span className="min-w-0 break-words text-ink-muted">
                  {step.note}
                </span>
              ) : null}
              {step.tries > 1 ? (
                <span className="text-ink-muted">second try</span>
              ) : null}
              <StepTime step={step} />
            </li>
          );
        })}
      </ol>
      {current?.startedAt && current.name !== "code_map" ? (
        <LatestActivity
          events={events}
          since={current.startedAt}
          repo={project.repo}
        />
      ) : null}
      {readable ? (
        <section aria-label="UI spec">
          <h4 className="mb-1 font-semibold">UI spec</h4>
          <UiSpecView project={project.name} onOpenUiSpec={onOpenUiSpec} />
        </section>
      ) : null}
    </>
  );
}

function LatestActivity({
  events,
  since,
  repo,
}: {
  events: readonly RunEvent[];
  since: string;
  repo: string | null | undefined;
}) {
  const now = useNow(true);
  const calls = useMemo(
    () => latestActivity(events, since, repo),
    [events, since, repo],
  );
  const last = calls[0];
  const quiet = last ? now - Date.parse(last.at) : 0;
  return (
    <section aria-label="Latest activity">
      <h4 className="font-semibold">Latest activity</h4>
      {last === undefined ? (
        <p className="text-ink-muted">Waiting for the agent's first action</p>
      ) : (
        <>
          {quiet >= QUIET_MS ? (
            <p>Still working · last action {secondsAgo(quiet)}</p>
          ) : null}
          <ul className="mt-1 flex flex-col gap-0.5 text-xs">
            {calls.map((call) => (
              <li key={call.seq} className="flex gap-1.5">
                <span title={call.text} className="truncate font-mono">
                  {call.text}
                </span>
                <span className="shrink-0 text-ink-muted tabular-nums">
                  · {secondsAgo(now - Date.parse(call.at))}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function PlanFailed({
  project,
  runKey,
  feature,
  blocker,
  reason,
  onOpenUiSpec,
}: {
  project: string;
  runKey: string;
  /** What it planned, which Retry plans again; null for the whole product. */
  feature: string | null;
  /** Why the feature can't be planned now. */
  blocker: WorkBlocker | null;
  reason: string;
  onOpenUiSpec: () => void;
}) {
  const key = `${project}/${runKey}`;
  const [hidden, setHidden] = useState(dismissed.has(key));
  const generate = useGeneratePlan(project);
  const agent = useStartBlocker(project);
  if (hidden) {
    return null;
  }
  return (
    <section
      aria-label="Planning failed"
      className="flex flex-wrap items-center gap-2 rounded-lg border border-danger/40 bg-danger/10 p-4 text-sm"
    >
      <CircleX aria-hidden className="size-4 shrink-0 text-danger" />
      <p role="alert" className="min-w-0 flex-1 break-words">
        {feature === null ? "Planning" : `Planning ${feature}`} failed: {reason}
      </p>
      <UiSpecLink text={reason} onOpen={onOpenUiSpec} />
      <ReasonButton
        variant="outline"
        size="sm"
        reason={
          generate.isPending
            ? "Starting the planner…"
            : feature === null
              ? agent
              : (blocker?.reason ?? null)
        }
        onClick={() => {
          generate.mutate(feature, {
            onError: (error) => {
              showToast(
                `Couldn't start the planner: ${error.message}`,
                "error",
              );
            },
          });
        }}
      >
        <RotateCw aria-hidden />
        Retry
      </ReasonButton>
      {feature === null ? (
        <OpenSettingsLink reason={agent} project={project} />
      ) : (
        <BlockerLink blocker={blocker} />
      )}
      <Button
        variant="ghost"
        size="sm"
        onClick={() => {
          dismissed.add(key);
          setHidden(true);
        }}
      >
        <X aria-hidden />
        Dismiss
      </Button>
    </section>
  );
}
