import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { ProjectSummary } from "@/entities/project";
import { api, body, queryKeys } from "@/shared/api";

/** Forget a creation whose rollback left paths behind; its card goes at once. */
export function useDismissJob(job: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      await body(
        api.POST("/api/jobs/{job_id}/dismiss", {
          params: { path: { job_id: job } },
        }),
      );
    },
    onSuccess: () => {
      queryClient.setQueryData<ProjectSummary[]>(queryKeys.projects, (list) =>
        list?.filter((project) => project.job_id !== job),
      );
      void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    },
  });
}
