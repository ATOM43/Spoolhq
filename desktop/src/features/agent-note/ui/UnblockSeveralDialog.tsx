import { Play } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import type { Ticket } from "@/entities/ticket";
import {
  Button,
  describedBy,
  Dialog,
  Field,
  ReasonButton,
  Textarea,
} from "@/shared/ui";

import { NOTE_MAX } from "../model/send";
import {
  groupByReason,
  ticketErrors,
  useUnblockSeveral,
} from "../model/several";
import { NoteOption } from "./NoteOption";

/** The daemon takes this many at once. */
const MOST = 50;

/**
 * Unblock several tickets with one note: grouped by the first line of the block reason,
 * a checkbox per ticket and one per group, nothing ticked at first. Reasons are untrusted
 * plain text. A ticket the daemon refuses says why at its row, and nothing changed then.
 */
export function UnblockSeveralDialog({
  project,
  tickets,
  open,
  onClose,
}: {
  project: string;
  /** The blocked tickets that don't wait in the queue already. */
  tickets: readonly Ticket[];
  open: boolean;
  onClose: () => void;
}) {
  const id = useId();
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [note, setNote] = useState("");
  const [reset, setReset] = useState(true);
  const [runAll, setRunAll] = useState(true);
  const send = useUnblockSeveral(project);
  const errors = ticketErrors(send.error);
  // One that left the list meanwhile (unblocked elsewhere) isn't sent.
  const chosen = tickets.filter((t) => picked.has(t.id)).map((t) => t.id);
  const toggle = (ids: readonly string[], on: boolean) => {
    const next = new Set(picked);
    for (const ticketId of ids) {
      if (on) {
        next.add(ticketId);
      } else {
        next.delete(ticketId);
      }
    }
    setPicked(next);
    send.reset();
  };
  const close = () => {
    send.reset();
    setPicked(new Set());
    onClose();
  };
  const reason =
    chosen.length === 0
      ? "Choose a ticket first"
      : chosen.length > MOST
        ? `Choose at most ${String(MOST)} tickets`
        : note.trim() === ""
          ? "Write a note for the agent first"
          : send.isPending
            ? "Waiting for the daemon to answer"
            : null;
  const count = `${String(chosen.length)} ${chosen.length === 1 ? "ticket" : "tickets"}`;

  return (
    <Dialog
      open={open}
      onClose={close}
      title="Unblock several tickets"
      className="max-w-[560px]"
    >
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (reason === null) {
            send.mutate(
              {
                tickets: chosen,
                note: note.trim(),
                resetRetries: reset,
                runAll,
              },
              {
                onSuccess: () => {
                  setNote("");
                  close();
                },
              },
            );
          }
        }}
      >
        <div className="flex max-h-72 flex-col gap-3 overflow-auto rounded-md border p-3">
          {groupByReason(tickets).map((group) => {
            const ids = group.tickets.map((t) => t.id);
            const on = ids.filter((ticketId) => picked.has(ticketId)).length;
            return (
              <fieldset key={group.reason} className="flex flex-col gap-1">
                <label className="flex items-start gap-2 text-sm font-medium">
                  <GroupBox
                    checked={on === ids.length}
                    some={on > 0 && on < ids.length}
                    onChange={(all) => {
                      toggle(ids, all);
                    }}
                  />
                  <span className="line-clamp-2 break-words">
                    {group.reason}
                  </span>
                </label>
                <ul className="flex flex-col gap-1 pl-6">
                  {group.tickets.map((ticket) => {
                    const error = errors.get(ticket.id);
                    const errorId = `${id}-${ticket.id}`;
                    return (
                      <li key={ticket.id} className="text-sm">
                        <label className="flex items-start gap-2">
                          <input
                            type="checkbox"
                            className="mt-1"
                            checked={picked.has(ticket.id)}
                            aria-describedby={error ? errorId : undefined}
                            onChange={(event) => {
                              toggle([ticket.id], event.target.checked);
                            }}
                          />
                          <span className="font-mono text-xs leading-5">
                            {ticket.id}
                          </span>
                          <span className="min-w-0 break-words">
                            {ticket.meta.title}
                          </span>
                        </label>
                        {error ? (
                          <p
                            id={errorId}
                            role="alert"
                            className="pl-6 text-danger"
                          >
                            {error}
                          </p>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </fieldset>
            );
          })}
        </div>
        <Field
          id={`${id}-note`}
          label="Note to the agent"
          hint={`Every chosen ticket gets it. Up to ${String(NOTE_MAX)} characters.`}
        >
          <Textarea
            id={`${id}-note`}
            required
            maxLength={NOTE_MAX}
            rows={3}
            value={note}
            aria-describedby={describedBy(`${id}-note`)}
            onChange={(event) => {
              setNote(event.target.value);
            }}
          />
        </Field>
        <NoteOption checked={reset} onChange={setReset}>
          Reset retry count
        </NoteOption>
        <NoteOption checked={runAll} onChange={setRunAll}>
          Then continue with Run all
        </NoteOption>
        {send.isError ? (
          <p
            role="alert"
            className="text-sm wrap-anywhere whitespace-pre-line text-danger"
          >
            {errors.size > 0
              ? "Nothing was unblocked: fix or untick the tickets marked above."
              : `Couldn't unblock them: ${send.error.message}`}
          </p>
        ) : null}
        <div className="flex items-center justify-end gap-2 border-t pt-4">
          <Button type="button" variant="outline" onClick={close}>
            Cancel
          </Button>
          <ReasonButton type="submit" reason={reason}>
            <Play aria-hidden />
            Unblock {chosen.length > 0 ? count : ""}
          </ReasonButton>
        </div>
      </form>
    </Dialog>
  );
}

/** The group's checkbox: a dash while only some of its tickets are ticked. */
function GroupBox({
  checked,
  some,
  onChange,
}: {
  checked: boolean;
  some: boolean;
  onChange: (checked: boolean) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = some;
    }
  }, [some]);
  return (
    <input
      ref={ref}
      type="checkbox"
      className="mt-1"
      checked={checked}
      onChange={(event) => {
        onChange(event.target.checked);
      }}
    />
  );
}
