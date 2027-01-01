/**
 * TanStack Query keys for daemon data, in one place so the event bridge can invalidate
 * a project's runs and tickets without importing those slices.
 */
export const queryKeys = {
  projects: ["projects"] as const,
  project: (name: string) => ["projects", name] as const,
  // Under the project's key: whether the plan can move depends on the project's state.
  planMove: (project: string, to: string) =>
    ["projects", project, "plan-move", to] as const,
  // Under it: a save, a confirmation and the job's run events change it.
  context: (project: string) => ["projects", project, "context"] as const,
  // Not under it: the open dialog's question stays as it was asked.
  planMoveQuestion: (project: string, to: string) =>
    ["plan-move", project, to] as const,
  tickets: (project: string) => ["tickets", project] as const,
  // Under the tickets' key: invalidating a project's tickets refreshes these too.
  plan: (project: string) => ["tickets", project, "plan"] as const,
  uiSpec: (project: string) => ["tickets", project, "ui-spec"] as const,
  uiText: (project: string) => ["tickets", project, "ui-text"] as const,
  uiReferences: (project: string) =>
    ["tickets", project, "ui-references"] as const,
  uiScreens: (project: string) => ["tickets", project, "ui-screens"] as const,
  followUps: (project: string) => ["tickets", project, "follow-ups"] as const,
  features: (project: string) => ["tickets", project, "features"] as const,
  // Not under it: each answer checks whether the planner could start.
  feature: (project: string, id: string) => ["features", project, id] as const,
  ticket: (project: string, id: string) =>
    ["tickets", project, "detail", id] as const,
  runs: (project: string) => ["runs", project] as const,
  agents: ["agents"] as const,
  models: (project: string, backend: string, baseUrl: string) =>
    ["agents", "models", project, backend, baseUrl] as const,
  settings: ["settings"] as const,
  agentDefaults: ["settings", "agents"] as const,
  endpoints: ["settings", "endpoints"] as const,
  version: ["version"] as const,
  // Not under ["projects"], so run events don't refetch the spec while it is edited.
  spec: (project: string) => ["spec", project] as const,
  // Not under ["projects"] either, so run events don't reset the Settings tab's form.
  projectSettings: (project: string) => ["project-settings", project] as const,
  // Polled on its own while a check runs.
  commandsCheck: (project: string) => ["commands-check", project] as const,
  // Its own entry: it caches the bare body, and the Settings tab's entry needs the ETag.
  runLimits: (project: string) =>
    ["project-settings", project, "limits"] as const,
  // Polled on its own (sync runs outside ticket runs), so not under ["projects"].
  tracker: (project: string) => ["tracker", project] as const,
  deletion: (project: string) => ["deletion", project] as const,
  templates: ["templates"] as const,
  // Rust's update state, not the daemon's.
  update: ["update"] as const,
  job: (id: string) => ["jobs", id] as const,
};
