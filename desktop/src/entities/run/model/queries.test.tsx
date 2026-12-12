import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { api, queryKeys } from "@/shared/api";

import { useRunLimits } from "./queries";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn() } };
});

describe("useRunLimits", () => {
  it("reads the limits without filling the Settings tab's entry, which needs the ETag", async () => {
    vi.mocked(api.GET).mockResolvedValue({
      data: { settings: { limits: { gate_retries: 1, review_retries: 1 } } },
      response: new Response(null, { headers: { ETag: '"e1"' } }),
    } as never);
    const client = new QueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useRunLimits("demo"), { wrapper });

    await waitFor(() => {
      expect(result.current?.maxAttempts).toBe(3);
    });
    // Sharing it left the Settings tab an entry with no ETag, so Save sent no If-Match (428).
    expect(
      client.getQueryData(queryKeys.projectSettings("demo")),
    ).toBeUndefined();
  });
});
