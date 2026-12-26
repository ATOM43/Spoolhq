import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { Ticket } from "@/entities/ticket";
import { api, DaemonError, queryKeys } from "@/shared/api";

/** Refetch what unblocking changes; queueing sends no event that would. */
function useRefresh(project: string) {
  const queryClient = useQueryClient();
  return () =>
    Promise.all(
      [
        queryKeys.projects,
        queryKeys.runs(project),
        queryKeys.tickets(project),
      ].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
    );
}

export interface UnblockSeveral {
  tickets: string[];
  note: string;
  resetRetries: boolean;
  runAll: boolean;
}

/** `POST …/run/unblock`: all of them or none. */
export async function unblockSeveral(project: string, ask: UnblockSeveral) {
  return api.POST("/api/projects/{name}/run/unblock", {
    params: { path: { name: project } },
    body: {
      tickets: ask.tickets,
      note: ask.note,
      reset_retries: ask.resetRetries,
      then: ask.runAll ? "run_all" : "stop",
    },
  });
}

export function useUnblockSeveral(project: string) {
  const refresh = useRefresh(project);
  return useMutation({
    mutationFn: (ask: UnblockSeveral) => unblockSeveral(project, ask),
    onSettled: refresh,
  });
}

/** Take a ticket out of the queue; it stays blocked. */
export function useLeaveQueue(project: string) {
  const refresh = useRefresh(project);
  return useMutation({
    mutationFn: (ticketId: string) =>
      api.DELETE("/api/projects/{name}/run/unblock/{ticket_id}", {
        params: { path: { name: project, ticket_id: ticketId } },
      }),
    onSettled: refresh,
  });
}

export interface BlockedGroup {
  /** The first line of the reason (untrusted). */
  reason: string;
  tickets: Ticket[];
}

/** Blocked tickets by the first line of their reason, in plan order. */
export function groupByReason(tickets: readonly Ticket[]): BlockedGroup[] {
  const groups = new Map<string, Ticket[]>();
  for (const ticket of tickets) {
    const text = ticket.activity?.reason?.trim().split("\n")[0]?.trim();
    const reason = text ? text : "No reason recorded";
    groups.set(reason, [...(groups.get(reason) ?? []), ticket]);
  }
  return [...groups].map(([reason, found]) => ({ reason, tickets: found }));
}

/** Why each ticket was refused, by id; empty when the error isn't about tickets. */
export function ticketErrors(error: unknown): Map<string, string> {
  const found = new Map<string, string>();
  if (error instanceof DaemonError && error.detail.kind === "api") {
    const { problems } = error.detail;
    for (const problem of Array.isArray(problems) ? problems : []) {
      const { ticket_ids: ids, message } = problem as {
        ticket_ids?: unknown;
        message?: unknown;
      };
      for (const id of Array.isArray(ids) ? ids : []) {
        found.set(String(id), String(message));
      }
    }
  }
  return found;
}
