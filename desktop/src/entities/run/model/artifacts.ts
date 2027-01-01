import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { api, body, DaemonError, type Schemas } from "@/shared/api";

import { useRunEvents, type RunEvent } from "./events";

export type GatesReport = Schemas["GatesReport"];
export type GateReport = Schemas["GateReport"];
export type CoverageReport = Schemas["CoverageReport"];
export type ReviewReport = Schemas["ReviewReport"];
export type DiffReport = Schemas["DiffReport"];
export type DiffFile = Schemas["DiffFile"];

type Artifact = "gates" | "review" | "diff";
type Report<A extends Artifact> = {
  gates: GatesReport;
  review: ReviewReport;
  diff: DiffReport;
}[A];

const PATHS = {
  gates: "/api/projects/{name}/runs/{run_id}/attempts/{number}/gates",
  review: "/api/projects/{name}/runs/{run_id}/attempts/{number}/review",
  diff: "/api/projects/{name}/runs/{run_id}/attempts/{number}/diff",
} as const;

/** The daemon's 404 `not_ready`: the step hasn't written the report yet. A marker of
 * its own, not null, so the cache can tell it from a report and never keep it. */
export const NOT_READY = "not_ready";

async function load<A extends Artifact>(
  artifact: A,
  project: string,
  runId: number,
  attempt: number,
): Promise<Report<A> | typeof NOT_READY> {
  try {
    // One path type for the call: the three share their parameters.
    const path = PATHS[artifact] as (typeof PATHS)["gates"];
    const report: unknown = await body(
      api.GET(path, {
        params: { path: { name: project, run_id: runId, number: attempt } },
      }),
    );
    return report as Report<A>;
  } catch (error) {
    if (
      error instanceof DaemonError &&
      error.detail.kind === "api" &&
      error.detail.code === "not_ready"
    ) {
      return NOT_READY;
    }
    throw error;
  }
}

/**
 * One attempt's gates, review or diff report; null before its step wrote it. `stamp`
 * is the `seq` of the event that last changed it (its step ending), so a new one
 * fetches again: live updates come from events, never polling. The previous report
 * stays on screen while the next loads.
 */
export function useArtifact<A extends Artifact>(
  artifact: A,
  project: string,
  runId: number | null,
  attempt: number | null,
  stamp = 0,
) {
  return useQuery({
    queryKey: ["run-artifact", project, runId, attempt, artifact, stamp],
    queryFn: () => load(artifact, project, runId ?? 0, attempt ?? 0),
    enabled: runId !== null && attempt !== null,
    placeholderData: keepPreviousData,
    // A written report never changes; a not-ready answer is stale at once, so any
    // mount, focus or invalidation asks again.
    staleTime: (query) => (query.state.data === NOT_READY ? 0 : Infinity),
    select: (data) => (data === NOT_READY ? null : data),
    retry: false,
  });
}

const BUILT_IN: Record<string, string> = {
  ui_shell: "App shell",
  file_size: "File size",
  test_guard: "Test guard",
  secret_scan: "Secret scan",
  bug_proof: "Bug proof",
};

/** How a gate is named in the UI: the command gates by name, the built-in ones in words. */
export const gateLabel = (name: string): string => BUILT_IN[name] ?? name;

export interface ArtifactStamps {
  gates: number;
  review: number;
  diff: number;
}

const ENDED = new Set(["passed", "failed", "skipped"]);

/** The `seq` after which each report last changed (0: none yet): a gates or review
 * `step` ending rewrites its report, and the commit's `run.phase` writes the diff. */
export function artifactStamps(events: readonly RunEvent[]): ArtifactStamps {
  const stamps = { gates: 0, review: 0, diff: 0 };
  for (const { type, data, seq } of events) {
    if (type === "run.phase" && data.phase === "commit") {
      stamps.diff = seq;
    } else if (type === "step" && ENDED.has(String(data.state))) {
      if (data.step === "gates") {
        stamps.gates = seq;
      } else if (data.step === "review") {
        stamps.review = seq;
      }
    }
  }
  return stamps;
}

/** A running attempt's report stamps from its live events, for a view that shows its
 * reports without the run view open (the ticket drawer). */
export function useLiveStamps(
  project: string,
  runId: number,
  attempt: number,
): ArtifactStamps {
  const { events } = useRunEvents({
    project,
    runId,
    startAttempt: attempt,
    since: 0,
    live: true,
  });
  return useMemo(() => artifactStamps(events), [events]);
}
