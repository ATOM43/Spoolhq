import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { Dialog } from "./dialog";

const dialog = () => screen.getByRole<HTMLDialogElement>("dialog");

it("Escape asks the content when the dialog isn't closable", () => {
  const onClose = vi.fn();
  const onEscape = vi.fn();
  render(
    <Dialog
      open
      title="D"
      closable={false}
      onEscape={onEscape}
      onClose={onClose}
    >
      <input />
    </Dialog>,
  );
  expect(
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" }),
  ).toBe(false);
  expect(onEscape).toHaveBeenCalledTimes(1);
  expect(onClose).not.toHaveBeenCalled();
});

it("stays when the browser closes it although it isn't closable", () => {
  const onClose = vi.fn();
  const view = render(
    <Dialog open title="D" closable={false} onClose={onClose}>
      <input />
    </Dialog>,
  );
  act(() => {
    dialog().close();
  });
  expect(dialog().open).toBe(true);
  expect(onClose).not.toHaveBeenCalled();
  view.rerender(
    <Dialog open title="D" onClose={onClose}>
      <input />
    </Dialog>,
  );
  act(() => {
    dialog().close();
  });
  expect(onClose).toHaveBeenCalledTimes(1);
});
