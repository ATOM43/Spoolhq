import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  loadSettings,
  saveSettings,
  useProjectBlocker,
  useProject,
} from "@/entities/project";
import { api, body, queryKeys, type Schemas } from "@/shared/api";

import { useAgentBlocker } from "./queries";

export type AgentDefaults = Schemas["AgentDefaults"];
/** `agents.default` of a project that doesn't set it (the daemon's model default). */
export const DEFAULT_BACKEND = "claude-code-cli";

/** The backend and model a new project starts with (`[agents]` in config.toml). */
export function useAgentDefaults(enabled = true) {
  return useQuery({
    queryKey: queryKeys.agentDefaults,
    queryFn: () => body(api.GET("/api/settings/agents")),
    enabled,
    retry: false,
  });
}

export function useSaveAgentDefaults() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (defaults: AgentDefaults) =>
      body(api.PUT("/api/settings/agents", { body: defaults })),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.agentDefaults, saved);
    },
  });
}

/** SET_UP_FIRST, or why this project's own agents can't start; null when they can. */
export function useProjectAgentBlocker(project: string): string | null {
  const nothing = useAgentBlocker();
  const problem = useProject(project).data?.agents_problem;
  return nothing ?? (problem ? sentence(problem) : null);
}

/** Why nothing that starts an agent can start in this project: `useProjectBlocker`
 * or `useProjectAgentBlocker`. */
export function useStartBlocker(project: string): string | null {
  const agent = useProjectAgentBlocker(project);
  return useProjectBlocker(project) ?? agent;
}

/** Why the planner can't start here, whatever the other roles need; null when it can. */
export function usePlannerBlocker(project: string): string | null {
  const nothing = useAgentBlocker();
  const problem = useProject(project).data?.agents_problem;
  // The daemon names the first role that can't start, and the planner is checked first.
  const planner = problem?.startsWith("the planner") ? sentence(problem) : null;
  return useProjectBlocker(project) ?? nothing ?? planner;
}

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

type Data = Record<string, unknown>;
const record = (value: unknown) => (value ?? {}) as Data;

/** `settings` with the user's default backend and its model; the rest stays. */
export function withDefaults(settings: Data, defaults: AgentDefaults): Data {
  const agents = record(settings.agents);
  const backends = record(agents.backends);
  const backend = defaults.default_backend ?? DEFAULT_BACKEND;
  return {
    ...settings,
    agents: {
      ...agents,
      default: backend,
      backends: {
        ...backends,
        [backend]: {
          ...record(backends[backend]),
          model: defaults.default_model,
        },
      },
    },
  };
}

/** Write the user's default backend and model into the project's `project.yaml`. */
export function useApplyDefaults(project: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (defaults: AgentDefaults) => {
      const { settings, etag } = await loadSettings(project);
      return saveSettings(project, withDefaults(settings, defaults), etag);
    },
    onSuccess: () =>
      Promise.all(
        [queryKeys.project(project), queryKeys.projectSettings(project)].map(
          (queryKey) => queryClient.invalidateQueries({ queryKey }),
        ),
      ),
  });
}
