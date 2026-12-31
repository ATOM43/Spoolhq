import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

import { useProject } from "./queries";

export type Confirmation = Schemas["Confirmation"];

export const CONFIRM_FIRST =
  "Check and confirm this project's commands at the top of its page first";

export const FINISH_MOVE_FIRST = "Finish moving the plan first";

/** Why nothing of the project may run: its plan is half moved, or the commands from the
 * repository wait for the user. Null when it may. */
export function useProjectBlocker(project: string): string | null {
  const data = useProject(project).data;
  if (data?.plan.open_move) {
    return FINISH_MOVE_FIRST;
  }
  return data?.confirmation ? CONFIRM_FIRST : null;
}

/** Confirm the values with the hash that was shown. Refused when the repository has others
 * by now; either way the project is read again, so the new ones appear. */
export function useConfirmCommands(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (hash: string) =>
      body(
        api.POST("/api/projects/{name}/confirm", {
          params: { path: { name: project } },
          body: { hash },
        }),
      ),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: queryKeys.project(project) }),
  });
}
