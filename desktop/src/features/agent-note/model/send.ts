import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, queryKeys } from "@/shared/api";

import { unblockSeveral } from "./several";

export type NoteKind = "unblock" | "changes";

export const NOTE_MAX = 4000;

/** Unblock (`…/unblock`) or request changes (`…/reject`): a new attempt with the note. */
export function useSendNote(project: string, ticketId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      kind,
      note,
      resetRetries,
      then,
    }: {
      kind: NoteKind;
      note: string;
      resetRetries: boolean;
      /** For Unblock: `alone` ends after the ticket; the others wait in the queue of
       * the run that goes on, or start one. */
      then: "alone" | "stop" | "run_all";
    }) => {
      const path = { name: project, ticket_id: ticketId };
      if (kind === "unblock" && then !== "alone") {
        return unblockSeveral(project, {
          tickets: [ticketId],
          note,
          resetRetries,
          runAll: then === "run_all",
        });
      }
      return kind === "unblock"
        ? api.POST("/api/projects/{name}/tickets/{ticket_id}/unblock", {
            params: { path },
            body: { note, reset_retries: resetRetries },
          })
        : api.POST("/api/projects/{name}/tickets/{ticket_id}/reject", {
            params: { path },
            body: { note },
          });
    },
    onSettled: () =>
      Promise.all(
        [
          queryKeys.projects,
          queryKeys.runs(project),
          queryKeys.tickets(project),
        ].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      ),
  });
}
