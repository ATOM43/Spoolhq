import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/shared/api";

import { Resolutions } from "./Resolutions";

const applied: Schemas["ResolutionView"] = {
  run_id: 4,
  attempt: 2,
  status: "applied",
  block: "no progress: attempts 1 and 2 failed the same way, review (item 3)",
  reason: "A row without an origin revision has nothing to link to.",
  changes: [
    {
      what: "item 3",
      before: "Each row links",
      after: "<b>Each row with both links</b>",
    },
    { what: 'case "rows link"', before: "{}", after: null },
  ],
  commit: "1a2b3c4d5e6f",
  ignored: [],
};

describe("Resolutions", () => {
  it("shows nothing for a ticket the resolver never acted on", () => {
    const { container } = render(<Resolutions resolutions={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("marks a touched ticket and lists every change, before and after, as text", () => {
    render(<Resolutions resolutions={[applied]} />);
    expect(
      screen.getByText("Changed by SpoolHQ's resolver"),
    ).toBeInTheDocument();
    expect(screen.getByText("item 3")).toBeInTheDocument();
    expect(screen.getByText("Each row links")).toBeInTheDocument();
    expect(
      screen.getByText("<b>Each row with both links</b>"),
    ).toBeInTheDocument();
    expect(screen.getByText('case "rows link"')).toBeInTheDocument();
    expect(screen.getByText("(none)")).toBeInTheDocument();
    expect(screen.getByText("1a2b3c4")).toBeInTheDocument();
  });

  it("says the work was sent back, without the mark of a changed ticket", () => {
    const changes = [{ what: "work sent back", before: null, after: "Do it" }];
    render(<Resolutions resolutions={[{ ...applied, changes }]} />);
    expect(
      screen.getByText("SpoolHQ's resolver sent the work back"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/after attempt 2: sent the work back/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Changed by SpoolHQ's resolver")).toBeNull();
  });

  it("does not call a declined block changed", () => {
    render(
      <Resolutions
        resolutions={[
          { ...applied, status: "declined", changes: [], commit: null },
        ]}
      />,
    );
    expect(
      screen.getByText("SpoolHQ's resolver changed nothing"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Changed by SpoolHQ's resolver")).toBeNull();
  });
});
