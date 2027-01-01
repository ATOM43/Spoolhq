import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "@/shared/lib";

/**
 * A modal dialog on the native <dialog>, which traps focus and closes on Escape
 * without injecting inline styles (see the CSP).
 */
export function Dialog({
  open,
  onClose,
  title,
  description,
  closable = true,
  onEscape,
  className,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string | undefined;
  /** False: Escape does nothing but `onEscape` (the content offers the way out). */
  closable?: boolean;
  /** Escape in a dialog that isn't closable now: ask first. */
  onEscape?: (() => void) | undefined;
  /** Extra classes, such as another width. */
  className?: string | undefined;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (element === null) {
      return;
    }
    if (open && !element.open) {
      element.showModal();
    } else if (!open && element.open) {
      element.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialog}
      aria-label={title}
      onClose={(event) => {
        // Chromium closes two dialogs at one Escape when nothing was clicked in between.
        if (open && !closable) {
          event.currentTarget.showModal();
        } else {
          onClose();
        }
      }}
      onCancel={(event) => {
        if (!closable) {
          event.preventDefault();
          onEscape?.();
        }
      }}
      // Canceled here too, where the browser gives no cancel event that can be.
      onKeyDown={(event) => {
        if (!closable && event.key === "Escape") {
          event.preventDefault();
          onEscape?.();
        }
      }}
      className={cn(
        "m-auto w-full max-w-xl rounded-lg border bg-surface p-6 text-ink shadow-lg backdrop:bg-black/50",
        className,
      )}
    >
      {open ? (
        <>
          <h2 className="text-lg font-semibold">{title}</h2>
          {description ? (
            <p className="mt-1 text-sm text-ink-muted">{description}</p>
          ) : null}
          <div className="mt-6">{children}</div>
        </>
      ) : null}
    </dialog>
  );
}
