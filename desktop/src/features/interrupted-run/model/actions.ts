import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, body, queryKeys } from "@/shared/api";

/** Resume exactly this interrupted run in its worktree, or discard it (the worktree goes,
 * the ticket returns to Ready); then refetch what either changes. */
export function useInterruptedRun(
  project: string,
  runId: number,
  ticket: string,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (what: "resume" | "discard") => {
      await (what === "resume"
        ? body(
            api.POST("/api/projects/{name}/run/resume", {
              params: { path: { name: project }, query: { run_id: runId } },
            }),
          )
        : body(
            api.POST("/api/projects/{name}/tickets/{ticket_id}/discard", {
              params: { path: { name: project, ticket_id: ticket } },
            }),
          ));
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
