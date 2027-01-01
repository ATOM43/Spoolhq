import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TicketAttempt } from "@/entities/ticket";
import { api, DaemonError, subscribeEvents } from "@/shared/api";

import { AttemptChecks } from "./AttemptChecks";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn() }, subscribeEvents: vi.fn() };
});

type Listener = Parameters<typeof subscribeEvents>[1];
const GET = vi.mocked(api.GET) as unknown as ReturnType<
  typeof vi.fn<(path: string) => unknown>
>;
const SUBSCRIBE = vi.mocked(subscribeEvents);
const notReady = () =>
  Promise.reject(
    new DaemonError({
      kind: "api",
      status: 404,
      code: "not_ready",
      message: "not ready",
      field: null,
      etag: null,
      current: null,
    }),
  );
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response(null) });
const FAILED = {
  stopped: false,
  results: [
    { name: "test", state: "failed" },
    { name: "lint", state: "passed" },
  ],
};

const attempt = (status: string): TicketAttempt => ({
  number: 4,
  kind: "implement",
  status,
  backend: null,
  model: null,
  input_tokens: 0,
  output_tokens: 0,
  cost_micro_usd: null,
  started_at: "2026-12-01T10:00:00Z",
  ended_at: status === "running" ? null : "2026-12-01T10:05:00Z",
  run_id: 7,
  never_started: false,
});

let gates: () => unknown;
let review: () => unknown;
let listener: Listener | null;

beforeEach(() => {
  listener = null;
  gates = notReady;
  review = notReady;
  GET.mockReset().mockImplementation((path: string) => {
    if (path.endsWith("/events")) {
      return ok({ items: [], total: 0, next_after: null });
    }
    return path.endsWith("/gates") ? gates() : review();
  });
  SUBSCRIBE.mockReset().mockImplementation((_options, onEvent) => {
    listener = onEvent;
    return () => undefined;
  });
});

function show(status: string) {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <AttemptChecks project="p" attempt={attempt(status)} />
    </QueryClientProvider>,
  );
}

describe("AttemptChecks", () => {
  it("waits for a running attempt's gates, then shows them when written", async () => {
    show("running");
    expect(
      await screen.findByText("Gates: waiting for the result"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Gates: not run")).toBeNull();
    await waitFor(() => {
      expect(listener).not.toBeNull();
    });
    gates = () => ok(FAILED);
    act(() => {
      listener?.({
        seq: 52,
        type: "step",
        run_id: 7,
        attempt: 4,
        data: { step: "gates", state: "failed" },
      } as unknown as Parameters<Listener>[0]);
    });
    expect(
      await screen.findByText("Gates: 1 of 2 passed · test failed"),
    ).toBeInTheDocument();
  });

  it("says not run for an ended attempt with no gate step", async () => {
    show("error");
    expect(await screen.findByText("Gates: not run")).toBeInTheDocument();
    expect(SUBSCRIBE).not.toHaveBeenCalled();
  });

  it("lists the review's follow-ups, and not what was sent back", async () => {
    const problem = {
      kind: "breaks",
      file: "form.tsx",
      location: "Form",
      against: { file: "list.tsx", location: "12" },
      problem: "Misses the preset.",
      when: "Opens **it** while loading.",
      fix: "Wait for the query.",
      covered_by: null,
      weight: "edge",
    };
    review = () =>
      ok({
        verdict: "changes_requested",
        items: [],
        scope_findings: [],
        product_problems: [
          problem,
          { ...problem, weight: "main", problem: "A dead end." },
        ],
      });
    show("changes_requested");
    const list = await screen.findByRole("list", { name: "Follow-ups" });
    expect(list.children).toHaveLength(1);
    for (const text of ["Follow-up", "Misses the preset.", problem.when]) {
      expect(list).toHaveTextContent(text);
    }
    expect(screen.queryByText("A dead end.")).toBeNull();
  });
});
