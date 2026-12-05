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
        }}
        branch="main"
      />,
    );
    expect(screen.getByRole("alert").textContent).toBe(
      "The file is invalid, so the ticket can't run: the file is for T09, not T01",
    );
  });
});
