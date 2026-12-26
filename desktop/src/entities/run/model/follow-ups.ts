import { useQuery } from "@tanstack/react-query";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

type Problem = Schemas["ProductProblem"];

/** An edge case that neither goes back nor belongs to another ticket (the daemon's rule). */
export function isFollowUp(
  problem: Pick<Problem, "weight" | "covered_by">,
): boolean {
  return problem.weight === "edge" && !problem.covered_by;
}

/** "Replaces decision 001": the ticket itself asked for the change, so nothing went back. */
export function replacesDecision(
  problem: Pick<Problem, "replaces_decision">,
): string | null {
  return problem.replaces_decision
    ? `Replaces decision ${String(problem.replaces_decision).padStart(3, "0")}`
    : null;
}

/** "1 follow-up", "2 follow-ups". */
export function followUpCount(count: number): string {
  return `${String(count)} follow-up${count === 1 ? "" : "s"}`;
}

/** The follow-ups of the project's merged tickets, newest first. Refreshed with its tickets. */
export function useFollowUps(project: string) {
  return useQuery({
    queryKey: queryKeys.followUps(project),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/follow-ups", {
          params: { path: { name: project } },
        }),
      ),
    retry: false,
  });
}
