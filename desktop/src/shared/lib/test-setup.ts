import "@testing-library/jest-dom/vitest";

import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// How long `findBy…` and `waitFor` wait: 1 second isn't enough on a busy machine.
configure({ asyncUtilTimeout: 5_000 });

afterEach(() => {
  cleanup();
});

// jsdom has no layout, so nothing can scroll.
Element.prototype.scrollIntoView = () => undefined;

// jsdom has no modal dialogs; a minimal stand-in is enough for these tests.
if (typeof HTMLDialogElement.prototype.showModal !== "function") {
  const before = new WeakMap<HTMLDialogElement, Element | null>();
  HTMLDialogElement.prototype.showModal = function showModal(
    this: HTMLDialogElement,
  ) {
    before.set(this, document.activeElement);
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
    this.open = false;
    const opener = before.get(this); // gets the focus back, as in a browser
    if (opener instanceof HTMLElement && opener.isConnected) {
      opener.focus();
    }
    this.dispatchEvent(new Event("close"));
  };
}
