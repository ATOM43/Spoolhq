import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AcceptanceSection } from "./AcceptanceSection";

const TEXT = "ticket: T01\ncases:\n- name: items\n  item: 1\n";

describe("AcceptanceSection", () => {
  it("says none are written yet", () => {
    render(<AcceptanceSection acceptance={null} branch="main" />);
    expect(screen.getByText(/None yet/)).toBeTruthy();
  });

  it("shows the file, where it is and that the implementer can't change it", () => {
    render(
      <AcceptanceSection
        acceptance={{
          path: "tests/acceptance/T01.yaml",
          text: TEXT,
          cases: 2,
          error: null,
          declined: [],
          withdrawn: [],
        }}
        branch="main"
      />,
    );
    expect(screen.getByText("tests/acceptance/T01.yaml")).toBeTruthy();
    expect(screen.getByText(/2 cases in/).textContent).toContain(
      "the implementer can't change it",
    );
    expect(document.querySelector("pre")?.textContent).toBe(TEXT);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/No case checks/)).toBeNull();
    expect(screen.queryByText(/won't run these cases/)).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it.each([
    [2, "2 cases, 1 withdrawn, in"],
    [1, "1 case, all withdrawn, in"],
  ])("lists the withdrawn cases, of %i", (cases, line) => {
    render(
      <AcceptanceSection
        acceptance={{
          path: "tests/acceptance/T01.yaml",
          text: TEXT,
          cases,
          error: null,
          declined: [],
          withdrawn: [
            { case: "rows link", item: 2, reason: "no start command" },
          ],
        }}
        branch="main"
      />,
    );
    expect(screen.getByText(/ withdrawn, in/).textContent).toContain(line);
    expect(
      screen.getByText(/won't run these cases, so the reviewer judges/),
    ).toBeTruthy();
    expect(screen.getByRole("listitem").textContent).toBe(
      "Withdrawn · rows link (item 2): no start command",
    );
  });

  it("lists the items no case checks, and why", () => {
    render(
      <AcceptanceSection
        acceptance={{
          path: "tests/acceptance/T01.yaml",
          text: TEXT,
          cases: 0,
          error: null,
          declined: [{ item: 2, reason: "it names no interface" }],
          withdrawn: [],
        }}
        branch="main"
      />,
    );
    expect(screen.getByText(/0 cases in/)).toBeTruthy();
    expect(screen.getByText(/No case checks these items/)).toBeTruthy();
    expect(screen.getByRole("listitem").textContent).toBe(
      "Item 2: it names no interface",
    );
  });

  it("says why an invalid file stops the ticket", () => {
    render(
      <AcceptanceSection
        acceptance={{
          path: "tests/acceptance/T01.yaml",
          text: "x",
          cases: 0,
          error: "the file is for T09, not T01",
          declined: [],
          withdrawn: [],
        }}
        branch="main"
      />,
    );
    expect(screen.getByRole("alert").textContent).toBe(
      "The file is invalid, so the ticket can't run: the file is for T09, not T01",
    );
  });
});
