import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Row } from "../model/transcript";
import { Transcript } from "./Transcript";

// jsdom has no layout: that nothing gets wider than the panel needs a real browser.
describe("Transcript", () => {
  const target = `echo ${"A".repeat(2000)}`;
  const row: Row = {
    kind: "tool",
    seq: 1,
    name: "Bash",
    target,
    seconds: 3.14,
    result: { text: "the output", lines: 1, isError: false, exitCode: 0 },
  };
  const show = (rows: Row[]) =>
    render(<Transcript rows={rows} diff={null} onOpenDiff={() => undefined} />);

  it("shows the duration of a long command, and its output once opened", async () => {
    show([row]);
    const head = screen.getByRole("button", { name: /^Bash.*3\.1s$/ });
    expect(screen.queryByText("the output")).toBeNull();
    await userEvent.click(head);
    expect(screen.getByText("the output")).toBeVisible();
  });

  it("says that a long command is still running", () => {
    show([{ ...row, seconds: null, result: null }]);
    expect(
      screen.getByRole("button", { name: /^Bash.*Running$/ }),
    ).toBeVisible();
  });
});
