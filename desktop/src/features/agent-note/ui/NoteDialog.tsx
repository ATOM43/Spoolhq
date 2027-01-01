import { Play } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

import { useProject } from "@/entities/project";
import { goesOn, useCurrentRun, useRunLimits } from "@/entities/run";
import { useTicketDetail } from "@/entities/ticket";
import {
  Button,
  describedBy,
  Dialog,
  Field,
  ReasonButton,
  showToast,
  Textarea,
} from "@/shared/ui";

import { nextAttemptLine } from "../model/counter";
import { NoteOption } from "./NoteOption";
import { NOTE_MAX, useSendNote, type NoteKind } from "../model/send";

/**
 * D3 · Note to agent (480 px), shared by Unblock and Request changes: a required note
 * that the new attempt's prompt gets; for Unblock, a "Reset retry count" toggle.
 */
export function NoteDialog({
  project,
  ticketId,
  kind,
  open,
  summary,
  onClose,
  onStarted,
}: {
  project: string;
  ticketId: string;
  kind: NoteKind;
  open: boolean;
  /** The last failure or the review result, in a line or two. */
  summary: ReactNode;
  onClose: () => void;
  /** The attempt started: the caller switches to the Run tab. */
  onStarted: () => void;
}) {
  const id = useId();
  const [note, setNote] = useState("");
  const [reset, setReset] = useState(true);
  const current = useCurrentRun(project).data;
  // Run all, or the queue of other unblocked tickets, takes this one in turn.
  const joins = kind === "unblock" && goesOn(current);
  const others = useProject(project).data;
  const more = (others?.ready ?? 0) + (others?.unblock_queued ?? 0) > 0;
  const [asked, setAsked] = useState<boolean | null>(null);
  const runAll = asked ?? more;
  const send = useSendNote(project, ticketId);
  const counter = nextAttemptLine(
    useTicketDetail(project, ticketId).data?.ticket,
    useRunLimits(project),
    kind === "unblock" && reset,
  );
  const close = () => {
    send.reset();
    onClose();
  };
  const reason =
    note.trim() === ""
      ? "Write a note for the agent first"
      : send.isPending
        ? "Waiting for the daemon to answer"
        : null;

  return (
    <Dialog
      open={open}
      onClose={close}
      title={
        kind === "unblock"
          ? `Unblock ${ticketId}`
          : `Request changes on ${ticketId}`
      }
      className="max-w-[480px]"
    >
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (reason === null) {
            send.mutate(
              {
                kind,
                note: note.trim(),
                resetRetries: reset,
                then: runAll ? "run_all" : joins ? "stop" : "alone",
              },
              {
                onSuccess: () => {
                  setNote("");
                  close();
                  if (joins) {
                    showToast(`${ticketId} waits for its turn`);
                  } else {
                    onStarted();
                  }
                },
              },
            );
          }
        }}
      >
        <div className="rounded-md border bg-surface-sunken p-3 text-sm">
          {summary}
        </div>
        <Field
          id={id}
          label="Note to the agent"
          hint={`Added to the next attempt's prompt. Up to ${String(NOTE_MAX)} characters.`}
        >
          <Textarea
            id={id}
            required
            maxLength={NOTE_MAX}
            rows={4}
            value={note}
            aria-describedby={describedBy(id)}
            onChange={(event) => {
              setNote(event.target.value);
            }}
          />
        </Field>
        {kind === "unblock" ? (
          <>
            <NoteOption checked={reset} onChange={setReset}>
              Reset retry count
            </NoteOption>
            {joins && current?.mode === "all" ? (
              <p className="text-sm text-ink-muted">
                Run all is going: this ticket runs before the next ready one.
              </p>
            ) : (
              <NoteOption checked={runAll} onChange={setAsked}>
                Then continue with Run all
              </NoteOption>
            )}
          </>
        ) : null}
        {send.isError ? (
          <p
            role="alert"
            className="text-sm wrap-anywhere whitespace-pre-line text-danger"
          >
            Couldn't start the attempt: {send.error.message}
          </p>
        ) : null}
        <div className="flex items-center justify-end gap-2 border-t pt-4">
          {counter ? (
            <p className="mr-auto text-xs text-ink-muted">{counter}</p>
          ) : null}
          <Button type="button" variant="outline" onClick={close}>
            Cancel
          </Button>
          <ReasonButton type="submit" reason={reason}>
            <Play aria-hidden />
            {joins ? "Unblock in its turn" : "Start new attempt"}
          </ReasonButton>
        </div>
      </form>
    </Dialog>
  );
}
