import { kindOf, type Feature, type useFeatures } from "@/entities/feature";
import type { Ticket, TicketStatus } from "@/entities/ticket";

/** The list's groups, in the screens spec's order (Draft first, before approval). */
export const GROUP_ORDER: readonly TicketStatus[] = [
  "draft",
  "awaiting_approval",
  "blocked",
  "running",
  "ready",
  "done",
];

export interface Filters {
  search: string;
  /** A phase number as text, or "" for every phase. */
  phase: string;
}

export const NO_FILTERS: Filters = { search: "", phase: "" };

export function matches(ticket: Ticket, filters: Filters): boolean {
  const query = filters.search.trim().toLowerCase();
  return (
    (filters.phase === "" || String(ticket.meta.phase) === filters.phase) &&
    (query === "" ||
      ticket.id.toLowerCase().includes(query) ||
      ticket.meta.title.toLowerCase().includes(query))
  );
}

/** Non-empty groups in order; tickets keep the daemon's id order. */
export function groupTickets(
  tickets: readonly Ticket[],
): { status: TicketStatus; tickets: Ticket[] }[] {
  return GROUP_ORDER.map((status) => ({
    status,
    tickets: tickets.filter((ticket) => ticket.meta.status === status),
  })).filter((group) => group.tickets.length > 0);
}

type Features = NonNullable<ReturnType<typeof useFeatures>["data"]>;

export interface FeatureTickets {
  /** Null: the tickets without a brief. */
  id: string | null;
  feature: Feature | null;
  /** Why there is an id and no feature: its brief can't be read, or is gone. */
  problem: "unreadable" | "gone" | null;
  /** All of them, as the groups by status have them: by status, then by id. */
  tickets: Ticket[];
}

/** One group per brief that a ticket names: the features, then the bugs, the newest first in
 * each, then the tickets without one. */
export function featureGroups(
  tickets: readonly Ticket[],
  { features, invalid }: Features,
): FeatureTickets[] {
  const groups = new Map<string | null, Ticket[]>();
  for (const ticket of groupTickets(tickets).flatMap((g) => g.tickets)) {
    const id = ticket.meta.feature ?? null;
    groups.set(id, [...(groups.get(id) ?? []), ticket]);
  }
  const place = (id: string | null) =>
    id === null ? 2 : kindOf(id) === "bug" ? 1 : 0;
  const number = (id: string | null) => Number(id?.slice(1) ?? 0);
  return [...groups]
    .sort(([a], [b]) => place(a) - place(b) || number(b) - number(a))
    .map(([id, own]) => {
      const feature = features.find((f) => f.id === id) ?? null;
      const there = invalid.some((f) => f.id === id && f.file_name !== null);
      const problem = there ? "unreadable" : "gone";
      return {
        id,
        feature,
        problem: id === null || feature ? null : problem,
        tickets: own,
      };
    });
}

export const phases = (tickets: readonly Ticket[]): number[] =>
  [...new Set(tickets.map((ticket) => ticket.meta.phase))].sort(
    (a, b) => a - b,
  );

/** What approving the plan makes ready, for the D4 confirm. */
export function approvalSummary(tickets: readonly Ticket[]) {
  const done = new Set(
    tickets.filter((t) => t.meta.status === "done").map((t) => t.id),
  );
  const drafts = tickets.filter((ticket) => ticket.meta.status === "draft");
  return {
    phases: phases(drafts).length,
    review: drafts.filter((ticket) => ticket.meta.review_required),
    // The first draft whose dependencies are all done runs first after approval.
    firstUp:
      drafts.find((ticket) =>
        (ticket.meta.depends_on ?? []).every((dep) => done.has(dep)),
      ) ?? null,
  };
}

/** Hours without float noise: 38.5, not 38.50000001. */
export const hours = (value: number): string =>
  `${String(Math.round(value * 10) / 10)} h`;
