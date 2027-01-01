import { CircleAlert, CircleCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { SPEC_FILE, type ContextView } from "@/entities/project";
import { ConfirmDialog, ReasonButton } from "@/shared/ui";

/** Confirm: at once, or after a dialog that says where the text is committed to. */
export function ConfirmText({
  view,
  blocker,
  pending,
  error,
  onConfirm,
  onForget,
}: {
  view: ContextView;
  blocker: string | null;
  pending: boolean;
  error: string | null;
  onConfirm: () => void;
  /** The dialog was closed: its error goes too. */
  onForget: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const branch = view.commits_to;
  const problem = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (asking && error !== null) {
      problem.current?.focus(); // the button that had it was disabled meanwhile
    }
  }, [asking, error]);
  const close = () => {
    setAsking(false);
    onForget();
  };
  return (
    <>
      <ReasonButton
        size="sm"
        reason={pending ? "Confirming…" : blocker}
        onClick={() => {
          if (branch === null) {
            onConfirm();
          } else {
            setAsking(true);
          }
        }}
      >
        <CircleCheck aria-hidden />
        Confirm
      </ReasonButton>
      <ConfirmDialog
        // A conflict is solved in the editor.
        open={asking && branch !== null && (pending || blocker === null)}
        title={`Confirm ${SPEC_FILE}?`}
        consequence={`SpoolHQ commits ${SPEC_FILE} to ${branch ?? ""}${view.pushes ? " and pushes it" : ""}. In a public repository everyone can read it.`}
        action={view.pushes ? "Commit and push" : "Commit"}
        keep="Cancel"
        busy={pending ? "Committing…" : null}
        onCancel={close}
        onConfirm={onConfirm}
      >
        {pending ? (
          <p role="status" className="mt-4 text-sm text-ink-muted">
            Committing…
          </p>
        ) : null}
        {error !== null ? (
          <p
            ref={problem}
            role="alert"
            tabIndex={-1}
            className="mt-4 flex items-start gap-2 text-sm text-danger outline-none"
          >
            <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span className="min-w-0 break-words whitespace-pre-line">
              {error}
            </span>
          </p>
        ) : null}
      </ConfirmDialog>
    </>
  );
}
