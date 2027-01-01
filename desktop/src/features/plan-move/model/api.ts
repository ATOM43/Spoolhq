import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import type { ProjectDetail } from "@/entities/project";
import { api, body, queryKeys } from "@/shared/api";
import { showToast } from "@/shared/ui";

export type Place = ProjectDetail["plan"]["place"];

const MOVED: Record<Place, string> = {
  repository: "The plan is in the repository",
  machine: "The plan is on this machine",
};

/** What moving the plan to `to` would do, and why it can't be done now. The section's answer
 * is asked again when the project changes; the dialog's stays as the user reads it. */
export function useMovePreview(
  project: string,
  to: Place,
  { dialog = false, enabled = true } = {},
) {
  return useQuery({
    queryKey: dialog
      ? queryKeys.planMoveQuestion(project, to)
      : queryKeys.planMove(project, to),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/plan/move", {
          params: { path: { name: project }, query: { to } },
        }),
      ),
    enabled,
    retry: false,
    gcTime: 0, // never an old answer: opening asks anew
    staleTime: dialog ? Infinity : 0,
  });
}

/** Move the plan, or finish a move that was cut short. It goes on after the component is
 * gone, and a toast then says how it ended. */
export function useMovePlan(project: string) {
  const queryClient = useQueryClient();
  const shown = useRef(true);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);
  return useMutation({
    mutationFn: (to: Place) =>
      body(
        api.POST("/api/projects/{name}/plan/move", {
          params: { path: { name: project } },
          body: { to },
        }),
      ),
    onSettled: async (_, error, to) => {
      // After an error too: it may have left a move that isn't finished.
      await Promise.all(
        [
          queryKeys.projects,
          queryKeys.tickets(project),
          queryKeys.runs(project),
          queryKeys.projectSettings(project),
          queryKeys.spec(project),
        ].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      );
      if (error === null) {
        showToast(MOVED[to]);
      } else if (!shown.current) {
        showToast(
          `Couldn't move the plan of ${project}: ${error.message}`,
          "error",
        );
      }
    },
  });
}

/** Never say again why the plan stayed on this machine. */
export function useDismissStayed(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      body(
        api.POST("/api/projects/{name}/plan/stayed/dismiss", {
          params: { path: { name: project } },
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: queryKeys.project(project) }),
  });
}
