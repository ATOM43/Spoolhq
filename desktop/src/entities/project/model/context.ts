import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { api, body, queryKeys, type Schemas } from "@/shared/api";
import { showToast } from "@/shared/ui";

export type ContextView = Schemas["ContextView"];
export type DescribeJob = Schemas["DescribeJobView"];

/** The steps of a description, in order, with their titles. */
export const DESCRIBE_STEPS: readonly (readonly [
  DescribeJob["step"],
  string,
])[] = [
  ["graphify", "Getting Graphify"],
  ["code_map", "Mapping the code"],
  ["read", "Reading the project"],
];

/** How often a running job is read. */
export const CONTEXT_POLL_MS = 2000;

/**
 * What `CONTEXT.md` is worth, and the job that drafts it from the code, whoever started it.
 * Under the project's key, so a save, a confirmation and the job's own run events read it
 * again. When a job has ended, the spec and the project are loaded again.
 */
export function useContextView(project: string) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: queryKeys.context(project),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/context", {
          params: { path: { name: project } },
        }),
      ),
    refetchInterval: ({ state }) =>
      state.data?.job?.state === "running" ? CONTEXT_POLL_MS : false,
    retry: false,
  });
  const job = query.data?.job ?? null;
  const running = job?.state === "running";
  const ended = running ? null : (job?.run_id ?? null);
  const kept = job?.kept ? (job.notes.at(-1) ?? null) : null;
  const wasRunning = useRef(false);
  useEffect(() => {
    // Also for a job that ended while the app showed something else, or that a restart of
    // the daemon took away.
    if (!running && (ended !== null || wasRunning.current)) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.spec(project) });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.project(project),
        exact: true,
      });
      if (wasRunning.current && kept !== null) {
        showToast(kept); // a confirmed text has no bar that could say it
      }
    }
    wasRunning.current = running;
  }, [ended, kept, project, queryClient, running]);
  return query;
}

/** Put the job of an answer into the view, so that it shows at once. */
function useShowJob(project: string) {
  const queryClient = useQueryClient();
  const queryKey = queryKeys.context(project);
  return {
    show: async (job: DescribeJob) => {
      await queryClient.cancelQueries({ queryKey }); // an older answer may be on its way
      queryClient.setQueryData<ContextView>(
        queryKey,
        (view) => view && { ...view, job },
      );
    },
    refresh: () => {
      void queryClient.invalidateQueries({ queryKey });
    },
  };
}

/** Draft `CONTEXT.md` from the code; `true` replaces a text that the user wrote. */
export function useStartDescription(project: string) {
  const { show, refresh } = useShowJob(project);
  return useMutation({
    mutationFn: (replace: boolean) =>
      body(
        api.POST("/api/projects/{name}/context/draft", {
          params: { path: { name: project } },
          body: { replace },
        }),
      ),
    onSuccess: show,
    onSettled: refresh,
  });
}

/** Stop the job; answers once it ended, or after 15 s while it still stops. */
export function useCancelDescription(project: string) {
  const { show, refresh } = useShowJob(project);
  return useMutation({
    mutationFn: () =>
      body(
        api.POST("/api/projects/{name}/context/draft/cancel", {
          params: { path: { name: project } },
        }),
      ),
    onSuccess: show,
    onSettled: refresh,
  });
}

/** Confirm the text with this ETag; commits it when the plan is in the repository. */
export function useConfirmContext(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (etag: string) =>
      body(
        api.POST("/api/projects/{name}/context/confirm", {
          params: { path: { name: project } },
          body: { etag },
        }),
      ),
    onSuccess: (view) => {
      queryClient.setQueryData(queryKeys.context(project), view);
      showToast("CONTEXT.md is confirmed");
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    },
  });
}
