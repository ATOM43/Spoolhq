import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

export type Feature = Schemas["FeatureView"];
export type FeatureDetail = Schemas["FeatureDetailView"];

/** A brief as the daemon has it, and the ETag that its next change needs. */
export interface SavedBrief {
  feature: FeatureDetail;
  etag: string;
}

const PATH = "/api/projects/{name}/features/{feature_id}";
const at = (name: string, feature_id: string) => ({
  path: { name, feature_id },
});
/** How often a shown "can't be planned now" is asked again: some reasons end by themselves. */
const BLOCKED_POLL_MS = 5000;

async function brief(
  answer: Promise<{ data?: FeatureDetail; response: Response }>,
): Promise<SavedBrief> {
  const feature = await body(answer);
  const { response } = await answer;
  return { feature, etag: response.headers.get("ETag") ?? "" };
}

export const listFeatures = (project: string) =>
  body(
    api.GET("/api/projects/{name}/features", {
      params: { path: { name: project } },
    }),
  );

export function useFeatures(project: string) {
  return useQuery({
    queryKey: queryKeys.features(project),
    queryFn: () => listFeatures(project),
    retry: false,
  });
}

export const loadFeature = (project: string, id: string) =>
  brief(api.GET(PATH, { params: at(project, id) }));

/** One feature with its text, and why it can't be planned, edited or discarded now. */
export function useFeature(project: string, id: string | null) {
  return useQuery({
    enabled: id !== null,
    queryKey: queryKeys.feature(project, id ?? ""),
    queryFn: () => loadFeature(project, id ?? ""),
    refetchInterval: ({ state }) =>
      state.data?.feature.plan_blocked ? BLOCKED_POLL_MS : false,
    retry: false,
  });
}

export const createFeature = (
  project: string,
  input: Schemas["FeatureInput"],
) =>
  brief(
    api.POST("/api/projects/{name}/features", {
      params: { path: { name: project } },
      body: input,
    }),
  );

/** Rejects 412 `edit_conflict` when the brief isn't the one of `etag` any more. */
export const saveFeature = (
  project: string,
  id: string,
  input: Schemas["FeatureInput"],
  etag: string,
) =>
  brief(
    api.PUT(PATH, {
      params: { ...at(project, id), header: { "if-match": etag } },
      body: input,
    }),
  );

/** `edited` are the changed drafts that the user agreed to lose; 409 when there are others. */
export const discardFeature = (project: string, id: string, edited: string[]) =>
  body(
    api.POST(`${PATH}/discard`, { params: at(project, id), body: { edited } }),
  );

/** Read the project's features, tickets and counts again, after a change to `id`. */
export function useRefreshFeature(project: string) {
  const queryClient = useQueryClient();
  return useCallback(
    (id: string) =>
      Promise.all(
        [
          queryKeys.tickets(project),
          queryKeys.feature(project, id),
          queryKeys.projects,
        ].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      ),
    [project, queryClient],
  );
}
