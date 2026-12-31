import { act, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { Toaster } from "./toast";
import { showToast } from "./toast-store";

it("shows at the bottom left, away from the buttons at the top", () => {
  render(<Toaster />);
  act(() => {
    showToast("Project created");
  });
  const place = screen.getByText("Project created").parentElement;
  expect(place).toHaveClass("fixed", "bottom-4", "left-4");
  expect(place?.className).not.toMatch(/\btop-/);
});
