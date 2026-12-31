import {
  CircleCheck,
  CircleDashed,
  CircleX,
  KeyRound,
  LoaderCircle,
  RotateCw,
  TriangleAlert,
} from "lucide-react";

import {
  backendLabel as label,
  useAgents,
  type Backend,
} from "@/entities/agent";
import type { Schemas } from "@/shared/api";
import { Button, EmptyState, ReasonButton } from "@/shared/ui";

import { SET_UP_FIRST, useAgentBlocker } from "../model/queries";

import { DefaultAgents } from "./DefaultAgents";
import { EndpointsSection } from "./EndpointsSection";

const LOGIN_SOURCES = {
  saved: "saved login",
  oauth_token: "OAuth token",
  api_key: "API key",
};

/** Amber only when it blocks the user (no backend ready at all); the optional SDK key
 * never does. */
function BackendStatus({
  backend,
  blocking,
}: {
  backend: Backend;
  blocking: boolean;
}) {
  if (!backend.installed) {
    return (
      <span className="flex items-center gap-1.5 text-ink-muted">
        <CircleDashed aria-hidden className="size-4" />
        Not installed
      </span>
    );
  }
  if (!backend.logged_in && backend.name === "claude-agent-sdk") {
    return (
      <span className="flex items-center gap-1.5 text-ink-muted">
        <KeyRound aria-hidden className="size-4" />
        Needs an API key (optional)
      </span>
    );
  }
  if (!backend.logged_in) {
    const tone = blocking ? "text-warning" : "text-ink-muted";
    const { login, ways } = label(backend.name);
    // An expired login or a failed check isn't "not logged in" (T115).
    const problem = backend.login_problem;
    return (
      <>
        <span className={`flex items-center gap-1.5 ${tone}`}>
          <CircleX aria-hidden className="size-4 shrink-0" />
          {problem ??
            (ways ? "Not logged in. Do one of:" : `Not logged in — ${login}`)}
        </span>
        {ways && !problem ? (
          <ul className="ml-5.5 list-disc pl-4 text-xs text-ink-muted">
            {ways.map((way) => (
              <li key={way}>{way}</li>
            ))}
          </ul>
        ) : null}
      </>
    );
  }
  return (
    <span className="flex items-center gap-1.5 text-success">
      <CircleCheck aria-hidden className="size-4" />
      Logged in
      {backend.login_source ? ` (${LOGIN_SOURCES[backend.login_source]})` : ""}
    </span>
  );
}

/** SpoolHQ's own Graphify, which makes the code map; as `spool agents` says it. */
function graphifyText({ state, version, size }: Schemas["GraphifyView"]) {
  if (state === "unavailable") {
    return "Graphify · not available on this system";
  }
  const name = `Graphify ${version ?? ""}`;
  return state === "ready"
    ? `${name} · ready`
    : `${name} · is downloaded when it is first needed (${((size ?? 0) / 1_000_000).toFixed(0)} MB)`;
}

/** D2 · Agents: each backend's version and login status, and Graphify. */
export function AgentsTab() {
  const agents = useAgents();
  const blocking = useAgentBlocker() !== null;

  if (agents.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Looking for coding agents…
      </p>
    );
  }
  if (agents.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-danger">
          Couldn't list the agents: {agents.error.message}
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void agents.refetch()}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  }
  const { backends, graphify, fake_runner: fakeRunner } = agents.data;
  return (
    <div className="flex flex-col gap-4">
      {fakeRunner ? (
        <p
          role="status"
          className="rounded-md border border-warning/40 bg-warning/10 p-3 text-sm font-medium text-warning"
        >
          Fake runner (dev): {fakeRunner}
        </p>
      ) : null}
      {blocking ? (
        <p
          role="status"
          className="flex items-center gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm text-warning"
        >
          <TriangleAlert aria-hidden className="size-4 shrink-0" />
          {SET_UP_FIRST}
        </p>
      ) : null}
      {backends.length === 0 ? (
        <EmptyState
          icon={<CircleDashed aria-hidden />}
          title="No coding agents found"
          description="Install Claude Code or Codex and log in, or add an Anthropic API key in Accounts."
        />
      ) : (
        <ul className="flex flex-col divide-y rounded-md border">
          {backends.map((backend) => (
            <li key={backend.name} className="flex flex-col gap-1 p-3 text-sm">
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-medium">{label(backend.name).title}</span>
                <span className="font-mono text-xs text-ink-muted">
                  {backend.version ?? "—"}
                </span>
              </div>
              <BackendStatus backend={backend} blocking={blocking} />
              {backend.reason ? (
                <details className="text-xs text-ink-muted">
                  <summary className="cursor-pointer select-none">
                    Details
                  </summary>
                  <p className="mt-1 font-mono break-words">{backend.reason}</p>
                </details>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <p className="flex items-center gap-1.5 text-sm">
        {graphify.state === "ready" ? (
          <CircleCheck aria-hidden className="size-4 text-success" />
        ) : (
          <CircleDashed aria-hidden className="size-4 text-ink-muted" />
        )}
        {graphifyText(graphify)}
      </p>
      <p className="text-xs text-ink-muted">
        Set per project in its Settings tab
      </p>
      <div>
        <ReasonButton
          variant="outline"
          size="sm"
          reason={agents.isFetching ? "Checking now…" : null}
          onClick={() => void agents.refetch()}
        >
          <RotateCw aria-hidden />
          Check again
        </ReasonButton>
      </div>
      <DefaultAgents backends={backends} />
      <EndpointsSection />
    </div>
  );
}
