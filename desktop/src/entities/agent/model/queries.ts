import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

export type Agents = Schemas["AgentsView"];

/** The coding-agent backends the daemon found, as `spool agents` shows them. */
export function useAgents() {
  return useQuery({
    queryKey: queryKeys.agents,
    queryFn: () => body(api.GET("/api/agents")),
    retry: false,
  });
}

export type ModelSuggestions = Schemas["ModelSuggestions"];
export type ModelTest = Schemas["AgentTest"];
export type ModelTestResult = Schemas["AgentTestResult"];

/** How long the base URL must stay unchanged before its models are fetched. */
export const SETTLE_MS = 500;

/** Model suggestions for `backend`, in a project or for the default of new ones (null): live from `baseUrl` when set, else shipped (T82).
 * Fetches once `baseUrl` settles; a request still in flight when it changes is aborted. */
export function useModelSuggestions(
  project: string | null,
  backend: string,
  baseUrl: string,
) {
  const [settled, setSettled] = useState(baseUrl);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled(baseUrl);
    }, SETTLE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [baseUrl]);
  return useQuery({
    queryKey: queryKeys.models(project ?? "", backend, settled),
    // Reading `signal` makes React Query abort the request once its key is left behind.
    queryFn: ({ signal }) =>
      project === null
        ? body(
            api.GET("/api/agents/models", {
              params: { query: { backend } },
              signal,
            }),
          )
        : body(
            api.GET("/api/projects/{name}/agents/models", {
              params: {
                path: { name: project },
                query: { backend, base_url: settled || null },
              },
              signal,
            }),
          ),
    staleTime: 30_000,
    retry: false,
  });
}

/** One tiny request with this backend, model and endpoint; a fixed outcome back. */
export function testModel(project: string | null, test: ModelTest) {
  if (project === null) {
    return body(api.POST("/api/agents/test", { body: test }));
  }
  return body(
    api.POST("/api/projects/{name}/agents/test", {
      params: { path: { name: project } },
      body: test,
    }),
  );
}
