import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useLocation, useNavigate } from "react-router";

import { forgetProjectEvents } from "@/entities/project";
import { api, body, queryKeys, type Schemas } from "@/shared/api";
import { showToast } from "@/shared/ui";

export type Deletion = Schemas["DeletionView"];

/** What Home shows after a deletion that left something behind (router state). */
export interface Leftovers {
  name: string;
  left: string[];
}

/** What deleting `project` would remove, asked anew each time the dialog opens. */
export function useDeletion(project: string) {
  return useQuery({
    queryKey: queryKeys.deletion(project),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/deletion", {
          params: { path: { name: project } },
        }),
      ),
    retry: false,
    gcTime: 0,
  });
}

/** Delete `project`, then go Home. That goes on after the dialog is gone: the project's
 * page leaves by itself once the daemon stops knowing the project. */
export function useDeleteProject(project: string) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const onHome = useLocation().pathname === "/";
  const shown = useRef(true);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);
  return useMutation({
    mutationFn: (deleteRepo: boolean) =>
      body(
        api.POST("/api/projects/{name}/delete", {
          params: { path: { name: project } },
          body: {
            delete_repo: deleteRepo,
            confirm_name: deleteRepo ? project : null,
          },
        }),
      ),
    onSuccess: async ({ left }, deleteRepo) => {
      const leftovers: Leftovers = { name: project, left };
      await navigate("/", {
        replace: onHome,
        state: left.length > 0 ? { leftovers } : null,
      });
      if (left.length === 0) {
        showToast(
          `Project ${project}${deleteRepo ? " and its repository" : ""} deleted`,
        );
      }
      // A new project may get the same name: nothing of this one is kept.
      forgetProjectEvents(project);
      queryClient.removeQueries({
        predicate: ({ queryKey }) => queryKey.slice(1).includes(project),
      });
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    },
    onError: (error) => {
      if (!shown.current) {
        showToast(`Couldn't delete ${project}: ${error.message}`, "error");
      }
    },
  });
}
