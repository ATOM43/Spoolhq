import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

import type { Gate } from "./commands-form";

export type CommandsCheck = Schemas["CommandsCheckView"];
export type CheckedCommand = Schemas["CheckedCommand"];

/** While a check runs. */
export const CHECK_POLL_MS = 1_000;

const URL = "/api/projects/{name}/commands/check";

/** The project's latest check of its commands, read again while it runs. */
export function useCommandsCheck(project: string) {
  const queryClient = useQueryClient();
  const queryKey = queryKeys.commandsCheck(project);
  return useQuery({
    queryKey,
    queryFn: async () => {
      const before = queryClient.getQueryData<CommandsCheck | null>(queryKey);
      const now = await body(
        api.GET(URL, { params: { path: { name: project } } }),
      );
      if (before?.state === "running" && now?.state !== "running") {
        // What failed is in the project's answer.
        void queryClient.invalidateQueries({
          queryKey: queryKeys.project(project),
        });
      }
      return now;
    },
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? CHECK_POLL_MS : false,
  });
}

/** Check these commands, or with null the project's own. */
export function useStartCommandsCheck(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (commands: Partial<Record<Gate, string>> | null) =>
      body(
        api.POST(URL, {
          params: { path: { name: project } },
          body: { commands },
        }),
      ),
    onSuccess: (check) => {
      queryClient.setQueryData(queryKeys.commandsCheck(project), check);
    },
  });
}

export function useStopCommandsCheck(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      body(
        api.POST("/api/projects/{name}/commands/check/cancel", {
          params: { path: { name: project } },
        }),
      ),
    onSettled: () =>
      queryClient.invalidateQueries({
        queryKey: queryKeys.commandsCheck(project),
      }),
  });
}
