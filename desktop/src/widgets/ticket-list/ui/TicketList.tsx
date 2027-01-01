import {
  ChevronDown,
  ChevronRight,
  FilePen,
  LoaderCircle,
  Plus,
  RotateCw,
  SearchX,
  Sparkles,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import {
  isPlanning,
  useGeneratePlan,
  usePlan,
  type Plan,
} from "@/entities/plan";
import { useFeatures } from "@/entities/feature";
import type { ProjectDetail } from "@/entities/project";
import { isRunLive, useCurrentRun } from "@/entities/run";
import {
  STATUS_LOOK,
  useTickets,
  type Ticket,
  type TicketStatus,
} from "@/entities/ticket";
import { DiscardFeature, type WorkBlocker } from "@/features/new-work";
import { OpenSettingsLink, useStartBlocker } from "@/features/settings";
import {
  Button,
  EmptyState,
  Input,
  ReasonButton,
  showToast,
} from "@/shared/ui";

import {
  groupTickets,
  matches,
  NO_FILTERS,
  phases,
  type Filters,
} from "../model/groups";
import { BlockedBar } from "./BlockedBar";
import { FollowUps } from "./FollowUps";
import { PlanBanner } from "./PlanBanner";
import { PlanningPanel } from "./PlanningPanel";
import { SavedFeatures } from "./SavedFeatures";
import { TicketRow } from "./TicketRow";

const PROBLEM_TAG: Record<string, string> = {
  cycle: "In a cycle",
  missing_done_when: "No “Done when”",
  unknown_dependency: "Depends on a ticket that doesn't exist",
  duplicate_id: "Id used by more than one file",
  invalid_ticket: "The file is invalid",
};

/** Each ticket's first plan problem, as its row says it. */
function problemTags(plan: Plan | undefined): Map<string, string> {
  const tags = new Map<string, string>();
  for (const problem of plan?.problems ?? []) {
    for (const id of problem.ticket_ids) {
      if (!tags.has(id)) {
        tags.set(id, PROBLEM_TAG[problem.code] ?? problem.message);
      }
    }
  }
  return tags;
}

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
            project={project}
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

function Board({
  project,
  plan,
  planning,
  tickets,
  add,
  onOpen,
  onOpenBrief,
  onDiscard,
  blockerFor,
  onOpenSpec,
  onOpenUiSpec,
}: {
  project: ProjectDetail;
  plan: Plan;
  planning: boolean;
  tickets: Ticket[];
  add: ReactNode;
  onOpen: (id: string) => void;
  onOpenBrief: (id: string) => void;
  onDiscard: (id: string) => void;
  blockerFor: (id: string | null) => WorkBlocker | null;
  onOpenSpec: () => void;
  onOpenUiSpec: () => void;
}) {
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const allDone = tickets.every((ticket) => ticket.meta.status === "done");
  // "Show done" and the Done group's own toggle are one state; all done opens it.
  const [showDone, setShowDone] = useState(allDone);
  const shown = tickets.filter((ticket) => matches(ticket, filters));
  const statuses = new Map(tickets.map((t) => [t.id, t.meta.status]));
  const tags = problemTags(plan);
  // While re-planning the state is `planning`, and the drafts are still there to read.
  const drafts =
    plan.state === "draft" ||
    (plan.state === "planning" &&
      tickets.some((ticket) => ticket.meta.status === "draft"));
  const filtered = filters.search !== "" || filters.phase !== "";

  return (
    <div className="flex flex-col gap-4">
      {drafts ? (
        <PlanBanner
          project={project.name}
          plan={plan}
          planning={planning}
          tickets={tickets}
          onOpen={onOpen}
          onOpenBrief={onOpenBrief}
          onDiscard={onDiscard}
          blockerFor={blockerFor}
          onOpenSpec={onOpenSpec}
          onOpenUiSpec={onOpenUiSpec}
        />
      ) : null}
      <BlockedBar project={project.name} tickets={tickets} />
      <div className="flex flex-wrap items-center gap-3">
        <Input
          type="search"
          aria-label="Search tickets"
          placeholder="Search tickets"
          className="w-60"
          value={filters.search}
          onChange={(event) => {
            setFilters({ ...filters, search: event.target.value });
          }}
        />
        <select
          aria-label="Phase"
          className="h-9 rounded-md border bg-surface px-2 text-sm"
          value={filters.phase}
          onChange={(event) => {
            setFilters({ ...filters, phase: event.target.value });
          }}
        >
          <option value="">All phases</option>
          {phases(tickets).map((phase) => (
            <option key={phase} value={String(phase)}>
              Phase {phase}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={showDone}
            onChange={(event) => {
              setShowDone(event.target.checked);
            }}
          />
          Show done
        </label>
        <span className="ml-auto">{add}</span>
      </div>
      {shown.length === 0 ? (
        <EmptyState
          icon={<SearchX aria-hidden />}
          title="No tickets match."
          description="Try another search or phase."
          action={
            <Button
              variant="outline"
              onClick={() => {
                setFilters(NO_FILTERS);
              }}
            >
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-ink-muted">
              <tr>
                <th className="py-2 pr-3 pl-3 font-medium">ID</th>
                <th className="py-2 pr-3 font-medium">Ticket</th>
                <th className="py-2 pr-3 font-medium">Phase</th>
                <th className="py-2 pr-3 font-medium">Depends on</th>
                <th className="py-2 pr-3 font-medium">Est.</th>
                <th className="py-2 pr-3 font-medium">Review</th>
                <th className="py-2 pr-3 font-medium">Attempts</th>
                <th className="py-2 pr-3 font-medium">Usage</th>
                <th className="py-2 pr-3 font-medium">Status</th>
              </tr>
            </thead>
            {groupTickets(shown).map((group) => (
              <Group
                key={group.status}
                status={group.status}
                count={group.tickets.length}
                open={group.status !== "done" || showDone}
                onToggle={
                  group.status === "done"
                    ? () => {
                        setShowDone(!showDone);
                      }
                    : null
                }
              >
                {group.tickets.map((ticket) => (
                  <TicketRow
                    key={ticket.file_name}
                    project={project.name}
                    ticket={ticket}
                    statusOf={(id) => statuses.get(id)}
                    next={project.next_ticket === ticket.id}
                    problem={tags.get(ticket.id) ?? null}
                    onOpen={onOpen}
                  />
                ))}
              </Group>
            ))}
          </table>
        </div>
      )}
      {filtered && shown.length > 0 ? (
        <Button
          variant="link"
          size="sm"
          className="self-start"
          onClick={() => {
            setFilters(NO_FILTERS);
          }}
        >
          Clear filters
        </Button>
      ) : null}
    </div>
  );
}

function Group({
  status,
  count,
  open,
  onToggle,
  children,
}: {
  status: TicketStatus;
  count: number;
  open: boolean;
  /** Null: the group can't be collapsed. */
  onToggle: (() => void) | null;
  children: ReactNode;
}) {
  const { icon, tone, label } = STATUS_LOOK[status];
  const heading = (
    <span className="flex items-center gap-2">
      <span className={`flex items-center gap-1.5 [&_svg]:size-3.5 ${tone}`}>
        {icon}
        {label}
      </span>
      <span className="text-ink-muted">
        {count} {count === 1 ? "ticket" : "tickets"}
      </span>
    </span>
  );
  return (
    <tbody aria-label={label} data-group={status}>
      <tr className="border-t bg-surface-sunken text-xs">
        <th colSpan={9} scope="rowgroup" className="py-2 pl-3 font-medium">
          {onToggle ? (
            <button
              type="button"
              aria-expanded={open}
              onClick={onToggle}
              className="flex items-center gap-1"
            >
              {open ? (
                <ChevronDown aria-hidden className="size-3.5" />
              ) : (
                <ChevronRight aria-hidden className="size-3.5" />
              )}
              {heading}
            </button>
          ) : (
            heading
          )}
        </th>
      </tr>
      {open ? children : null}
    </tbody>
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
