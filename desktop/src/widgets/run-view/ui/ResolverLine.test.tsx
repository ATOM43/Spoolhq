import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { RunDetail } from "@/entities/run";

import { ResolverLine } from "./ResolverLine";

type Resolution = RunDetail["resolutions"][number];

const NOTE = "The resolver sent this attempt a note";
const CHANGED = "SpoolHQ's resolver changed this ticket before this attempt";

const resolution = (
  attempt: number,
  what: string,
  extra: Partial<Resolution> = {},
): Resolution => ({
  run_id: 7,
  attempt,
  status: "applied",
  block: "no progress",
  reason: "why",
  changes: [{ what, before: null, after: "<b>Return 'hi'.</b>" }],
  commit: null,
  ignored: [],
  ...extra,
});

function show(attempt: number | null, ...resolutions: Resolution[]) {
  const attempts = [1, 2, 3, 4, 5].map((number) => ({
    number,
    status: number === 4 ? "interrupted" : "changes_requested",
  }));
  const run = { id: 7, attempts } as RunDetail;
  return render(
    <ResolverLine run={run} attempt={attempt} resolutions={resolutions} />,
  ).container;
}

describe("ResolverLine", () => {
  it("opens to the note the attempt was sent", async () => {
    show(3, resolution(2, "unblock note"));
    const text = screen.getByText("<b>Return 'hi'.</b>");
    expect(text).not.toBeVisible();
    await userEvent.click(screen.getByText(NOTE));
    expect(text).toBeVisible();
  });

  it("says when the work was sent back, only for the attempt that got it", async () => {
    const line = "The resolver sent the work back";
    const view = show(3, resolution(2, "work sent back"));
    await userEvent.click(screen.getByText(line));
    expect(screen.getByText("<b>Return 'hi'.</b>")).toBeVisible();
    view.remove();
    show(4, resolution(2, "work sent back"));
    expect(screen.queryByText(line)).toBeNull();
    expect(screen.queryByText(CHANGED)).toBeNull();
  });

  it("shows a changed ticket for every later attempt", () => {
    show(4, resolution(2, "item 3"), resolution(2, "unblock note"));
    expect(screen.getByText(CHANGED)).toBeVisible();
    expect(screen.queryByText(NOTE)).toBeNull();
  });

  it("shows the note again to the attempt that repeats an interrupted one", () => {
    show(5, resolution(3, "unblock note"));
    expect(screen.getByText(NOTE)).toBeVisible();
  });

  it("shows nothing for a run without the field, instead of failing", () => {
    const run = { id: 7, attempts: [] };
    const { container } = render(
      <ResolverLine run={run} attempt={1} resolutions={undefined} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it.each([
    ["the attempt that blocked", 2, resolution(2, "item 3")],
    [
      "an attempt after the one that got the note",
      4,
      resolution(2, "unblock note"),
    ],
    [
      "a resolver that changed nothing",
      3,
      resolution(2, "item 3", { status: "declined" }),
    ],
    ["another run", 3, resolution(2, "item 3", { run_id: 6 })],
    ["a run with no attempt yet", null, resolution(2, "item 3")],
  ])("shows nothing for %s", (_name, attempt, found) => {
    expect(show(attempt, found)).toBeEmptyDOMElement();
  });
});
