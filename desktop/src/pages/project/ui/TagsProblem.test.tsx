import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { TagsProblem } from "./TagsProblem";

it("says which tags aren't on GitHub yet, and nothing once they are", () => {
  const text =
    "The tag of T04 isn't on GitHub yet; SpoolHQ tries again after the next merge";
  const { rerender } = render(<TagsProblem problem={text} />);
  expect(screen.getByRole("status")).toHaveTextContent(text);
  rerender(<TagsProblem problem={null} />);
  expect(screen.queryByRole("status")).toBeNull();
});
