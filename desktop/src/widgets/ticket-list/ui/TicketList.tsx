import { FilePen, LoaderCircle, Plus, RotateCw, Sparkles } from "lucide-react";
import { useState, type ReactNode } from "react";

import { isPlanning, useGeneratePlan, usePlan } from "@/entities/plan";
import { useFeatures } from "@/entities/feature";
import type { ProjectDetail } from "@/entities/project";
import { isRunLive, useCurrentRun } from "@/entities/run";
import { useTickets } from "@/entities/ticket";
import { DiscardFeature, type WorkBlocker } from "@/features/new-work";
import { OpenSettingsLink, useStartBlocker } from "@/features/settings";
import { Button, EmptyState, ReasonButton, showToast } from "@/shared/ui";

import { Board } from "./Board";
import { FollowUps } from "./FollowUps";
import { PlanningPanel } from "./PlanningPanel";
import { SavedFeatures } from "./SavedFeatures";

/** V2 · Tickets tab: plan review, board and approval queue in one list. */
export function TicketList({
  project,
  onOpen,
  onAdd,
  onNewWork,
  onOpenBrief,
  blockerFor: blockerOf,
  onOpenSpec,
  onOpenUiSpec,
}: {
  project: ProjectDetail;
  onOpen: (id: string) => void;
  /** Open the drawer on a new, empty ticket. */
  onAdd: () => void;
  onNewWork: () => void;
  /** Open a feature's brief. */
  onOpenBrief: (id: string) => void;
  /** Why a feature can't be planned now, as far as the app knows. */
  blockerFor: (id: string | null) => WorkBlocker | null;
  onOpenSpec: () => void;
  /** The UI part of the Spec tab. */
  onOpenUiSpec: () => void;
}) {
  const blockerFor = (id: string | null) => {
    const blocker = blockerOf(id);
    return blocker?.inTickets ? { ...blocker, link: null } : blocker;
  };
  const tickets = useTickets(project.name);
  const plan = usePlan(project.name);
  const features = useFeatures(project.name);
  const [discarding, setDiscarding] = useState<string | null>(null);
  const current = useCurrentRun(project.name).data;
  const running = isRunLive(current);
  const planning = isPlanning(plan.data);
  const add = (
    <span className="flex flex-wrap items-center gap-2">
      <ReasonButton
        variant="outline"
        reason={running ? "Wait for the run to finish" : null}
        onClick={onAdd}
      >
        <Plus aria-hidden />
        Add ticket
      </ReasonButton>
      {project.first_plan ? null : (
        <Button onClick={onNewWork}>
          <Sparkles aria-hidden />
          New work
        </Button>
      )}
    </span>
  );

  if (tickets.isPending || plan.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Loading tickets…
      </p>
    );
  }
  if (tickets.isError || plan.isError) {
    const error = tickets.error ?? plan.error;
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-danger">
          Couldn't load the tickets: {error?.message}
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void tickets.refetch();
            void plan.refetch();
          }}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  }
  const empty =
    tickets.data.tickets.length === 0 && plan.data.problems.length === 0;
  return (
    <div className="flex flex-col gap-4">
      <PlanningPanel
        project={project}
        plan={plan.data}
        hasTickets={!empty}
        blockerFor={blockerFor}
        onOpenUiSpec={onOpenUiSpec}
      />
      <SavedFeatures
        project={project.name}
        features={features}
        blockerFor={blockerFor}
        onOpenBrief={onOpenBrief}
        onDiscard={setDiscarding}
      />
      {!empty ? (
        <>
          <Board
            key={project.name} // the choices below it are the project's
            project={project}
            features={features}
            plan={plan.data}
            planning={planning}
            tickets={tickets.data.tickets}
            add={add}
            onOpen={onOpen}
            onOpenBrief={onOpenBrief}
            onDiscard={setDiscarding}
            blockerFor={blockerFor}
            onOpenSpec={onOpenSpec}
            onOpenUiSpec={onOpenUiSpec}
          />
          <FollowUps project={project.name} onOpen={onOpen} />
        </>
      ) : planning ? (
        project.first_plan ? null : (
          add
        )
      ) : !project.first_plan ? (
        <EmptyState
          icon={<Sparkles aria-hidden />}
          title="No tickets yet."
          description="Describe something new: the planner drafts its tickets for you to review and approve. Or add a ticket yourself."
          action={add}
        />
      ) : project.has_spec ? (
        <NoPlan project={project.name} add={add} />
      ) : (
        <EmptyState
          icon={<FilePen aria-hidden />}
          title="Write a spec and generate a plan, or add a ticket yourself."
          description="The spec (CONTEXT.md) says what the project should do; a ticket you add runs without one."
          action={
            <span className="flex flex-wrap items-center justify-center gap-2">
              <Button onClick={onOpenSpec}>Open Spec</Button>
              {add}
            </span>
          }
        />
      )}
      <DiscardFeature
        project={project.name}
        id={discarding}
        onClose={() => {
          setDiscarding(null);
        }}
      />
    </div>
  );
}

function NoPlan({ project, add }: { project: string; add: ReactNode }) {
  const generate = useGeneratePlan(project);
  const agent = useStartBlocker(project);
  const blocker = generate.isPending ? "Starting the planner…" : agent;
  return (
    <EmptyState
      icon={<Sparkles aria-hidden />}
      title="No plan yet."
      description="The planner reads the spec and drafts tickets for you to review and approve."
      action={
        <span className="flex flex-col items-center gap-2">
          <span className="flex flex-wrap items-center justify-center gap-2">
            <ReasonButton
              reason={blocker}
              onClick={() => {
                generate.mutate(null, {
                  onError: (error) => {
                    showToast(
                      `Couldn't start the planner: ${error.message}`,
                      "error",
                    );
                  },
                });
              }}
            >
              <Sparkles aria-hidden />
              Generate plan
            </ReasonButton>
            {add}
          </span>
          <OpenSettingsLink reason={agent} project={project} />
        </span>
      }
    />
  );
}
