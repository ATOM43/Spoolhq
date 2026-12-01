import {
  focusManager,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, DaemonError } from "@/shared/api";

import { artifactStamps, useArtifact } from "./artifacts";
import type { RunEvent } from "./events";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn() } };
});

const GET = vi.mocked(api.GET) as unknown as ReturnType<
  typeof vi.fn<() => unknown>
>;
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
const REPORT = { stopped: false, results: [] };
const ok = () =>
  Promise.resolve({ data: REPORT, response: new Response(null) });

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient();
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

async function refocus() {
  await act(async () => {
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await Promise.resolve();
  });
}

afterEach(() => {
  GET.mockReset();
  focusManager.setFocused(undefined);
});

describe("useArtifact", () => {
  it("never keeps a not-ready answer: the next ask gets the report", async () => {
    GET.mockImplementationOnce(notReady).mockImplementation(ok);
    const { result } = renderHook(() => useArtifact("gates", "p", 1, 4), {
      wrapper,
    });
    await waitFor(() => {
      expect(result.current.isSuccess).toBe(true);
    });
    expect(result.current.data).toBeNull();
    await refocus();
    await waitFor(() => {
      expect(result.current.data).toEqual(REPORT);
    });
    expect(GET).toHaveBeenCalledTimes(2);
  });

  it("keeps a written report and never asks again", async () => {
    GET.mockImplementation(ok);
    const { result } = renderHook(() => useArtifact("gates", "p", 1, 4), {
      wrapper,
    });
    await waitFor(() => {
      expect(result.current.data).toEqual(REPORT);
    });
    await refocus();
    await refocus();
    expect(GET).toHaveBeenCalledTimes(1);
  });
});

describe("artifactStamps", () => {
  const event = (seq: number, type: string, data: object) =>
    ({ seq, type, data }) as unknown as RunEvent;

  it("stamps each report at the event that last wrote it", () => {
    expect(
      artifactStamps([
        event(1, "step", { step: "gates", state: "running" }),
        event(2, "step", { step: "gates", state: "failed" }),
        event(3, "step", { step: "review", state: "passed" }),
        event(4, "run.phase", { phase: "commit" }),
        event(5, "step", { step: "gates", state: "running" }),
      ]),
    ).toEqual({ gates: 2, review: 3, diff: 4 });
  });
});
