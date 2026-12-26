import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { HistoryEntry, TicketDetail } from "@/entities/ticket";

import { HistorySection } from "./HistorySection";

const entry = (
  kind: HistoryEntry["kind"],
  title: string,
  extra: Partial<HistoryEntry> = {},
): HistoryEntry => ({
  ts: "2026-11-06T10:00:00Z",
  run_id: 7,
  attempt: 2,
  kind,
  title,
  texts: [{ label: "Reason", text: `text of ${title}` }],
  ...extra,
});

function show(history: HistoryEntry[], history_hidden = 0) {
  const onShowRun = vi.fn();
  const detail = { history, history_hidden, run: { id: 7 } } as TicketDetail;
  render(<HistorySection detail={detail} onShowRun={onShowRun} />);
  return onShowRun;
}

const EMPTY = "Nothing unusual happened: no blocks, no rejections.";

describe("HistorySection", () => {
  it("says so when nothing but a merge happened", () => {
    show([entry("merged", "Merged · 1a2b3c4")]);
    expect(screen.getByText(EMPTY)).toBeVisible();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("says how to get a cancelled run's commits back", async () => {
    const back = "git switch -c <name> refs/spoolhq/kept/T01/7";
    show([
      {
        ...entry("cancelled", "Cancelled · 3 commits kept"),
        texts: [{ label: "To get them back", text: back }],
      },
    ]);
    expect(screen.queryByText(EMPTY)).toBeNull();
    await userEvent.click(screen.getByText("Cancelled · 3 commits kept"));
    expect(screen.getByText(back)).toBeVisible();
  });

  it("opens the resolver, skipped rules and the last rejection only", () => {
    show([
      entry("gates_failed", "gates"),
      entry("review_rejected", "first review"),
      entry("review_rejected", "last review"),
      entry("blocked", "block"),
      entry("resolver", "resolver"),
      entry("unblocked", "unblock"),
      entry("rejected", "rejection"),
      entry("approved", "approval"),
      entry("case_withdrawn", "case"),
      entry("paused", "pause"),
      entry("waived", "rule"),
      entry("merged", "merge"),
    ]);
    expect(screen.queryByText(EMPTY)).toBeNull();
    const items = screen.getAllByRole("listitem");
    const open = items.filter((li) => li.querySelector("details[open]"));
    expect(
      open.map((li) => li.querySelector("summary > span")?.textContent),
    ).toEqual(["last review", "resolver", "rule"]);
    expect(screen.getByText("text of rule")).toBeVisible();
    expect(screen.getByText("text of block")).not.toBeVisible();
    // Never colour alone: each line has its icon and its label.
    expect(items.every((li) => li.querySelector("summary svg"))).toBe(true);
  });

  it("names an earlier run and links each attempt to the Run tab", async () => {
    const onShowRun = show([
      entry("resolver", "old", { run_id: 5, attempt: 1 }),
      entry("resolver", "new", { attempt: null }),
    ]);
    const [old, recent] = screen.getAllByRole("listitem") as [
      HTMLElement,
      HTMLElement,
    ];
    expect(within(old).getByText("Run 5")).toBeVisible();
    expect(within(recent).queryByText(/^Run/)).toBeNull();
    expect(within(recent).queryByRole("button")).toBeNull();
    await userEvent.click(
      within(old).getByRole("button", {
        name: "Show attempt 1 in the Run tab",
      }),
    );
    expect(onShowRun).toHaveBeenCalledWith({ runId: 5, attempt: 1 });
  });

  it("says how many older entries are hidden", () => {
    show([entry("blocked", "block")], 50);
    expect(screen.getByText("50 older entries are hidden.")).toBeVisible();
  });

  it("shows markup in a text as plain text", () => {
    const text = "<script>alert(1)</script> **bold** [x](javascript:y)";
    show([
      entry("resolver", "<b>title</b>", { texts: [{ label: "<i>", text }] }),
    ]);
    for (const shown of [text, "<b>title</b>", "<i>"]) {
      expect(screen.getByText(shown)).toBeVisible();
    }
    expect(document.querySelector("script, b, i, strong, a")).toBeNull();
  });
});
