import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, queryKeys } from "@/shared/api";

import { unblockSeveral } from "./several";

export type NoteKind = "unblock" | "changes";

const NOTE_MAX = 20_000;
export const NOTE_HINT = `Up to ${NOTE_MAX.toLocaleString("en-US")} characters.`;

/** Why the note can't be sent, as the daemon says it; it counts characters, not UTF-16 units. */
export function noteProblem(note: string): string | null {
  const length = Array.from(note.trim()).length;
  if (length === 0) {
    return "Write a note for the agent first";
  }
  return length > NOTE_MAX
    ? `The note is too long: ${NOTE_MAX.toLocaleString("en-US")} characters at most`
    : null;
}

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
