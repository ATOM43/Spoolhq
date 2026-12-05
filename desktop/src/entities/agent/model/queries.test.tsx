import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/shared/api";

import { SETTLE_MS, useModelSuggestions } from "./queries";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn() } };
});

type Init = {
  params: { query: { base_url: string | null } };
  signal: AbortSignal;
};
const GET = vi.mocked(api.GET) as unknown as ReturnType<
  typeof vi.fn<(path: string, init: Init) => Promise<unknown>>
>;

function Probe({ baseUrl }: { baseUrl: string }) {
  useModelSuggestions("demo", "codex-cli", baseUrl);
  return null;
}

const urls = () => GET.mock.calls.map(([, init]) => init.params.query.base_url);

describe("useModelSuggestions", () => {
  let client: QueryClient;
  const show = (baseUrl: string) => (
    <QueryClientProvider client={client}>
      <Probe baseUrl={baseUrl} />
    </QueryClientProvider>
  );

  beforeEach(() => {
    vi.useFakeTimers();
    client = new QueryClient();
    GET.mockReset();
    // Never answers, so a request stays in flight until it is aborted.
    GET.mockImplementation(() => new Promise(() => undefined));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("fetches once the base URL settles, not per keystroke", async () => {
    const view = render(show(""));
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(urls()).toEqual([null]); // the shipped list, at once
    for (const typed of [
      "h",
      "ht",
      "http://localhost:4000",
      "http://localhost:4000/v1",
    ]) {
      view.rerender(show(typed));
      await act(() => vi.advanceTimersByTimeAsync(SETTLE_MS - 1));
    }
    expect(urls()).toEqual([null]);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(urls()).toEqual([null, "http://localhost:4000/v1"]);
  });

  it("aborts a request still in flight when the base URL changes", async () => {
    const view = render(show("http://localhost:4000"));
    await act(() => vi.advanceTimersByTimeAsync(SETTLE_MS));
    const first = GET.mock.calls.at(-1)?.[1].signal;
    expect(first?.aborted).toBe(false);
    view.rerender(show("http://localhost:5000"));
    await act(() => vi.advanceTimersByTimeAsync(SETTLE_MS));
    expect(first?.aborted).toBe(true);
    expect(urls().at(-1)).toBe("http://localhost:5000");
  });
});
