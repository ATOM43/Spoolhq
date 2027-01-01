import { SearchX } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { useFeatures } from "@/entities/feature";
import type { Plan } from "@/entities/plan";
import type { ProjectDetail } from "@/entities/project";
import type { Ticket } from "@/entities/ticket";
import type { WorkBlocker } from "@/features/new-work";
import { Button, EmptyState } from "@/shared/ui";

import { useGroupBy } from "../model/group-by";
import {
  featureGroups,
  groupTickets,
  matches,
  NO_FILTERS,
  type Filters,
} from "../model/groups";
import { BlockedBar } from "./BlockedBar";
import { FeatureGroup } from "./FeatureGroup";
import { PlanBanner } from "./PlanBanner";
import { StatusGroup } from "./StatusGroup";
import { TicketRow } from "./TicketRow";
import { Toolbar } from "./Toolbar";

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

/** The plan's banner, the toolbar and the list. */
export function Board({
  project,
  features,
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
  features: ReturnType<typeof useFeatures>;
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
  const [chosen, setChosen] = useGroupBy(project.name);
  const hasFeatures = tickets.some((ticket) => ticket.meta.feature);
  const blocked = features.isPending
    ? "Loading the features…"
    : features.isError
      ? "The features couldn't be loaded"
      : null;
  const hasBugs = [
    ...(features.data?.features ?? []),
    ...(features.data?.invalid ?? []),
  ].some((brief) => brief.kind === "bug");
  const by = hasFeatures && blocked === null ? chosen : "status";
  const row = (ticket: Ticket) => (
    <TicketRow
      key={ticket.file_name}
      project={project.name}
      ticket={ticket}
      statusOf={(id) => statuses.get(id)}
      next={project.next_ticket === ticket.id}
      problem={tags.get(ticket.id) ?? null}
      onOpen={onOpen}
    />
  );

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
      <Toolbar
        tickets={tickets}
        filters={filters}
        onFilters={setFilters}
        showDone={showDone}
        onShowDone={setShowDone}
        groupBy={
          hasFeatures
            ? { value: by, hasBugs, blocked, onChange: setChosen }
            : null
        }
        add={add}
      />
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
            {by === "feature" && features.data
              ? featureGroups(tickets, features.data).map((group) => (
                  <FeatureGroup
                    key={group.id}
                    without={hasBugs ? "a feature or bug" : "a feature"}
                    group={group}
                    shown={group.tickets.filter((t) => matches(t, filters))}
                    showDone={showDone}
                    onShowDone={() => {
                      setShowDone(true);
                    }}
                    onOpenBrief={onOpenBrief}
                    row={row}
                  />
                ))
              : groupTickets(shown).map((group) => (
                  <StatusGroup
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
                    {group.tickets.map(row)}
                  </StatusGroup>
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
