import { CircleAlert, LoaderCircle } from "lucide-react";
import { useEffect, useRef, type RefObject } from "react";

import { Button, ConfirmDialog } from "@/shared/ui";

import { useMovePlan, useMovePreview, type Place } from "../model/api";

const ACTION: Record<Place, string> = {
  repository: "Move into the repository",
  machine: "Move to this machine",
};
/** With more files the list scrolls. */
const SHORT = 10;

function Busy({ text }: { text: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-ink-muted">
      <LoaderCircle aria-hidden className="size-4 animate-spin" />
      {text}
    </p>
  );
}

function Problem({ text }: { text: string }) {
  return (
    <p role="alert" className="flex items-start gap-2 text-danger">
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0 break-words whitespace-pre-line">{text}</span>
    </p>
  );
}

/** The names come from the repository, so they are plain text. */
function Files({ files }: { files: string[] }) {
  const long = files.length > SHORT;
  const title = `${String(files.length)} ${files.length === 1 ? "file" : "files"} in the commit`;
  return (
    <div className="flex flex-col gap-1">
      <p className="font-medium">{title}</p>
      <ul
        aria-label={title}
        // Focusable, so that the keyboard can scroll it.
        tabIndex={long ? 0 : undefined}
        className={
          long
            ? "max-h-52 overflow-auto rounded-md border bg-surface-sunken p-2"
            : undefined
        }
      >
        {files.map((file) => (
          <li key={file} className="font-mono text-xs break-all">
            {file}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Asks before moving the plan of `project` to `to`; mount it to open it. */
export function MovePlanDialog({
  project,
  to,
  returnFocus,
  onClose,
}: {
  project: string;
  to: Place;
  /** Gets the focus back when the dialog closes; after a move its section does, because the
   * button becomes another one. */
  returnFocus: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
}) {
  const moved = useRef(false);
  useEffect(
    () => () => {
      const button = returnFocus.current;
      (moved.current ? button?.closest("section") : button)?.focus();
    },
    [returnFocus],
  );
  const preview = useMovePreview(project, to, { dialog: true });
  const move = useMovePlan(project);
  const problem = preview.data?.problem ?? null;
  const blocked = move.isError
    ? null // the daemon checks everything again
    : preview.isPending
      ? "Checking…"
      : preview.isError
        ? "See what would change first"
        : problem;
  return (
    <ConfirmDialog
      open
      title={`${ACTION[to]}?`}
      consequence={preview.data?.question ?? ""}
      action={move.isError ? "Try again" : ACTION[to]}
      keep="Cancel"
      blocked={blocked}
      busy={move.isPending ? "Moving the plan…" : null}
      onCancel={onClose}
      onConfirm={() => {
        move.mutate(to, {
          onSuccess: () => {
            moved.current = true;
            onClose();
          },
        });
      }}
    >
      <div className="mt-4 flex flex-col gap-4 text-sm">
        {preview.isPending ? <Busy text="Checking…" /> : null}
        {preview.isError ? (
          <div className="flex flex-col items-start gap-2">
            <Problem text={preview.error.message} />
            <Button
              variant="outline"
              size="sm"
              onClick={() => void preview.refetch()}
            >
              Try again
            </Button>
          </div>
        ) : null}
        {problem !== null && move.isIdle ? <Problem text={problem} /> : null}
        {preview.data && preview.data.files.length > 0 ? (
          <Files files={preview.data.files} />
        ) : null}
        {move.isPending ? <Busy text="Moving the plan…" /> : null}
        {move.isError ? <Problem text={move.error.message} /> : null}
      </div>
    </ConfirmDialog>
  );
}
