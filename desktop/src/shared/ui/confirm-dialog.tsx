import type { ReactNode } from "react";

import { Dialog } from "./dialog";
import { ReasonButton } from "./reason-button";

/** D4: one pattern for every irreversible step; the body states the consequence. */
export function ConfirmDialog({
  open,
  title,
  consequence,
  action,
  keep = "Keep going",
  blocked = null,
  busy = null,
  destructive = false,
  onConfirm,
  onCancel,
  children,
}: {
  open: boolean;
  title: string;
  consequence: string;
  /** The action as a verb: "Cancel run". */
  action: string;
  /** The way out. */
  keep?: string;
  /** Why the action can't be chosen yet. */
  blocked?: string | null;
  /** What is going on: both buttons are disabled with it, and Escape does nothing. */
  busy?: string | null;
  destructive?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  /** Optional details under the consequence, such as counts. */
  children?: ReactNode;
}) {
  return (
    <Dialog
      open={open}
      onClose={onCancel}
      title={title}
      closable={busy === null}
    >
      <p className="text-sm">{consequence}</p>
      {children}
      <div className="mt-6 flex justify-end gap-2">
        <ReasonButton reason={busy} variant="outline" onClick={onCancel}>
          {keep}
        </ReasonButton>
        <ReasonButton
          reason={busy ?? blocked}
          variant={destructive ? "destructive" : "default"}
          onClick={onConfirm}
        >
          {action}
        </ReasonButton>
      </div>
    </Dialog>
  );
}
