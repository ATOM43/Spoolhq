import { useQuery } from "@tanstack/react-query";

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

/** Model suggestions for `backend`: live from `baseUrl` when set, else shipped (T82). */
export function useModelSuggestions(
  project: string,
  backend: string,
  baseUrl: string,
) {
  // shortcut: refetches as the base URL is typed; debounce if endpoints get slow.
  return useQuery({
    queryKey: queryKeys.models(project, backend, baseUrl),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/agents/models", {
          params: {
            path: { name: project },
            query: { backend, base_url: baseUrl || null },
          },
        }),
      ),
    staleTime: 30_000,
    retry: false,
  });
}

/** One tiny request with this backend, model and endpoint; a fixed outcome back. */
export function testModel(project: string, test: ModelTest) {
  return body(
    api.POST("/api/projects/{name}/agents/test", {
      params: { path: { name: project } },
      body: test,
    }),
  );
}
