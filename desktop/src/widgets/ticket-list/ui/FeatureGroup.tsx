import { ChevronDown, ChevronRight, CircleX } from "lucide-react";
import { useState, type ReactNode } from "react";

import { FeatureChip, FeatureStateLabel } from "@/entities/feature";
import type { Ticket } from "@/entities/ticket";

import type { FeatureTickets } from "../model/groups";

const PROBLEM = {
  unreadable: "The brief can't be read",
  gone: "The brief is gone",
} as const;

/** The tickets of one brief, or those without one. */
export function FeatureGroup({
  group: { id, feature, problem, tickets },
  without,
  shown,
  showDone,
  onShowDone,
  onOpenBrief,
  row,
}: {
  group: FeatureTickets;
  /** What the tickets lack that are in none: "a feature". */
  without: string;
  /** Those of its tickets that match the search and the filter. */
  shown: readonly Ticket[];
  showDone: boolean;
  onShowDone: () => void;
  onOpenBrief: (id: string) => void;
  row: (ticket: Ticket) => ReactNode;
}) {
  const done = tickets.filter((t) => t.meta.status === "done").length;
  const [open, setOpen] = useState(id === null || done < tickets.length);
  if (shown.length === 0) {
    return null;
  }
  const rows = showDone ? shown : shown.filter((t) => t.meta.status !== "done");
  const expanded = open && rows.length > 0;
  const Chevron = expanded ? ChevronDown : ChevronRight;
  return (
    <tbody
      aria-label={id ?? `Without ${without}`}
      data-group={id ?? `without ${without}`}
    >
      <tr className="border-t bg-surface-sunken text-xs">
        <th
          colSpan={9}
          scope="rowgroup"
          className="relative py-2 pr-3 pl-3 font-medium"
        >
          <span className="flex items-center gap-2">
            <button
              type="button"
              aria-expanded={expanded}
              aria-label={
                id === null ? `Tickets without ${without}` : `Tickets of ${id}`
              }
              onClick={() => {
                if (rows.length === 0) {
                  onShowDone(); // everything in it is done and hidden
                }
                setOpen(!expanded);
              }}
              // The whole line opens and closes the group, except the id.
              className="rounded-sm outline-none after:absolute after:inset-0 focus-visible:ring-[3px] focus-visible:ring-accent/50"
            >
              <Chevron aria-hidden className="size-3.5" />
            </button>
            {id === null ? (
              `Without ${without}`
            ) : problem === "gone" ? (
              <span className="font-mono">{id}</span>
            ) : (
              <span className="relative z-10">
                <FeatureChip id={id} onOpen={onOpenBrief} />
              </span>
            )}
            {feature ? (
              <span className="min-w-0 wrap-anywhere">{feature.title}</span>
            ) : null}
            {problem ? (
              <span className="flex items-center gap-1.5 text-danger">
                <CircleX aria-hidden className="size-3.5 shrink-0" />
                {PROBLEM[problem]}
              </span>
            ) : null}
            <span className="flex shrink-0 items-center gap-2 font-normal whitespace-nowrap">
              {feature ? <FeatureStateLabel feature={feature} /> : null}
              <span className="text-ink-muted">
                {done} of {tickets.length} done
              </span>
            </span>
          </span>
        </th>
      </tr>
      {expanded ? rows.map(row) : null}
    </tbody>
  );
}
