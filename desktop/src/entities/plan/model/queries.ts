import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

export type Plan = Schemas["PlanView"];
export type PlanProblem = Schemas["PlanProblemView"];
export type UiSpec = Schemas["PlanUiSpec"];

/**
 * Whether the planner is drafting tickets. The plan's state and its own run must agree:
 * the state says `planning` until the planner's thread exits, just after the run's last
 * event, so the run's status decides when it is over (T85).
 */
export function isPlanning(plan: Plan | undefined): boolean {
  return plan?.state === "planning" && plan.run?.status === "running";
}

/** Why the latest plan run failed, or null. A cancelled one didn't fail. */
export function planFailure(plan: Plan | undefined): string | null {
  const run = plan?.run;
  return run?.status === "blocked" || run?.status === "interrupted"
    ? (run.reason ?? "the planner stopped")
    : null;
}

/** Why planning `feature` (null: one that isn't saved yet) has to wait for other drafts. */
export function waitingDrafts(
  plan: Plan | undefined,
  feature: string | null,
): string | null {
  return plan?.state === "draft" &&
    (feature === null || plan.feature !== feature)
    ? `Approve or discard the drafts of ${plan.feature ?? "the plan"} first`
    : null;
}

/** The plan's state, size and problems. Its key sits under the project's tickets, so
 * the run events that refresh the tickets refresh it too. */
export function usePlan(project: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: queryKeys.plan(project),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/plan", {
          params: { path: { name: project } },
        }),
      ),
    retry: false,
  });
}

/** Plan one feature, or with null the whole product; the run events then report the planner's
 * progress. */
export function useGeneratePlan(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (feature: string | null) =>
      body(
        feature === null
          ? api.POST("/api/projects/{name}/plan/generate", {
              params: { path: { name: project } },
            })
          : api.POST("/api/projects/{name}/features/{feature_id}/plan", {
              params: { path: { name: project, feature_id: feature } },
            }),
      ),
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.runs(project) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({ queryKey: queryKeys.tickets(project) }),
      ]),
  });
}

/** `GET …/plan/ui-spec`: the plan's UI spec in parts; an error (404) without one. */
export function useUiSpec(project: string) {
  return useQuery({
    queryKey: queryKeys.uiSpec(project),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/plan/ui-spec", {
          params: { path: { name: project } },
        }),
      ),
    retry: false,
  });
}

/** `POST …/plan/cancel`: asks the planner to stop; its run then ends as `cancelled`. */
export function useCancelPlan(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      body(
        api.POST("/api/projects/{name}/plan/cancel", {
          params: { path: { name: project } },
        }),
      ),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: queryKeys.tickets(project) }),
  });
}

/** `POST …/plan/approve`: every draft becomes ready (409 `plan_invalid` otherwise). It can
 * also write the plan's stack into project.yaml, so the settings are read again. */
export function useApprovePlan(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      body(
        api.POST("/api/projects/{name}/plan/approve", {
          params: { path: { name: project } },
        }),
      ),
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({ queryKey: queryKeys.tickets(project) }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.projectSettings(project),
        }),
      ]),
  });
}

/** A problem as the banner links it: "Cycle T07 → T09 → T07", else its message. */
export function problemLabel(problem: PlanProblem): string {
  const ids = problem.ticket_ids;
  return problem.code === "cycle" && ids.length > 0
    ? `Cycle ${[...ids, ids[0]].join(" → ")}`
    : problem.message;
}
