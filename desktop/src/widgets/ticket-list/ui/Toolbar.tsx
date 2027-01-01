import { useId, type ReactNode } from "react";

import type { Ticket } from "@/entities/ticket";
import { Input, WithReason } from "@/shared/ui";

import { toGroupBy, type GroupBy } from "../model/group-by";
import { phases, type Filters } from "../model/groups";

const SELECT =
  "h-9 rounded-md border bg-surface px-2 text-sm disabled:bg-surface-sunken disabled:text-ink-muted";

/** What the list shows, and how: search, phase, grouping and the done tickets. */
export function Toolbar({
  tickets,
  filters,
  onFilters,
  showDone,
  onShowDone,
  groupBy,
  add,
}: {
  tickets: readonly Ticket[];
  filters: Filters;
  onFilters: (filters: Filters) => void;
  showDone: boolean;
  onShowDone: (show: boolean) => void;
  /** Null: no ticket has a brief, so there is nothing to choose. */
  groupBy: {
    value: GroupBy;
    hasBugs: boolean;
    /** Why it can't be changed now. */
    blocked: string | null;
    onChange: (value: GroupBy) => void;
  } | null;
  add: ReactNode;
}) {
  const id = useId();
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Input
        type="search"
        aria-label="Search tickets"
        placeholder="Search tickets"
        className="w-60"
        value={filters.search}
        onChange={(event) => {
          onFilters({ ...filters, search: event.target.value });
        }}
      />
      <select
        aria-label="Phase"
        className={SELECT}
        value={filters.phase}
        onChange={(event) => {
          onFilters({ ...filters, phase: event.target.value });
        }}
      >
        <option value="">All phases</option>
        {phases(tickets).map((phase) => (
          <option key={phase} value={String(phase)}>
            Phase {phase}
          </option>
        ))}
      </select>
      {groupBy ? (
        <span className="flex items-center gap-2 text-sm">
          <label htmlFor={`${id}-by`}>Group by</label>
          <WithReason id={`${id}-reason`} reason={groupBy.blocked}>
            <select
              id={`${id}-by`}
              className={SELECT}
              disabled={groupBy.blocked !== null}
              aria-describedby={groupBy.blocked ? `${id}-reason` : undefined}
              value={groupBy.value}
              onChange={(event) => {
                groupBy.onChange(toGroupBy(event.target.value));
              }}
            >
              <option value="status">Status</option>
              <option value="feature">
                {groupBy.hasBugs ? "Feature or bug" : "Feature"}
              </option>
            </select>
          </WithReason>
        </span>
      ) : null}
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={showDone}
          onChange={(event) => {
            onShowDone(event.target.checked);
          }}
        />
        Show done
      </label>
      <span className="ml-auto">{add}</span>
    </div>
  );
}
