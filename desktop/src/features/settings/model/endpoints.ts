import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

export type Endpoint = Schemas["EndpointView"];
export type EndpointInput = Schemas["EndpointInput"];
export type EndpointTestResult = Schemas["LastTest"];

/** The custom OpenAI-compatible endpoints defined on this machine (T78). */
export function useEndpoints() {
  return useQuery({
    queryKey: queryKeys.endpoints,
    queryFn: () => body(api.GET("/api/settings/endpoints")),
    retry: false,
  });
}

export function useRefreshEndpoints() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: queryKeys.endpoints });
}

/**
 * Add or change an endpoint. Plain calls, not mutations, so a typed key is never kept in
 * TanStack's mutation cache; the caller drops it once this resolves.
 */
export async function saveEndpoint(input: EndpointInput, isNew: boolean) {
  if (isNew) {
    await api.POST("/api/settings/endpoints", { body: input });
  } else {
    await api.PUT("/api/settings/endpoints/{name}", {
      params: { path: { name: input.name } },
      body: input,
    });
  }
}

/** Removes the endpoint and its key from the keychain. */
export async function deleteEndpoint(name: string) {
  await api.DELETE("/api/settings/endpoints/{name}", {
    params: { path: { name } },
  });
}

/** Reachable and Calls tools against the form's values; a typed key is used once. */
export function testEndpoint(input: EndpointInput) {
  return body(api.POST("/api/settings/endpoints/test", { body: input }));
}

/** A model's context window on endpoint `name`, kept on this machine; null clears it. */
export function setContextWindow(
  name: string,
  model: string,
  contextWindow: number | null,
) {
  return body(
    api.PUT("/api/settings/endpoints/{name}/context-window", {
      params: { path: { name } },
      body: { model, context_window: contextWindow },
    }),
  );
}
