import { useMutation } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";

import {
  discardFeature,
  useFeature,
  useRefreshFeature,
} from "@/entities/feature";
import { useTickets } from "@/entities/ticket";
import { ConfirmDialog } from "@/shared/ui";

/** How the daemon names an edited UI spec beside the tickets' ids. */
const UI_DRAFT = "UI.md";

/** Asks before a feature's brief and drafts go, naming each. When they changed meanwhile, the
 * daemon refuses and the new list is asked about. */
export function DiscardFeature({
  project,
  id,
  onClose,
}: {
  project: string;
  /** Null: closed. */
  id: string | null;
  onClose: () => void;
}) {
  const query = useFeature(project, id);
  const tickets = useTickets(project).data?.tickets ?? [];
  const refresh = useRefreshFeature(project);
  const discard = useMutation({
    mutationFn: (edited: string[]) => discardFeature(project, id ?? "", edited),
    onSuccess: () => {
      close();
    },
    onSettled: () => refresh(id ?? ""),
  });
  const close = () => {
    discard.reset(); // the next feature starts without this one's error
    onClose();
  };
  const feature = query.data?.feature;
  const titleOf = (draft: string) =>
    draft === UI_DRAFT
      ? "The UI spec"
      : (tickets.find((t) => t.id === draft)?.meta.title ?? "");
  const edited = feature?.edited ?? [];
  const others = (feature?.tickets ?? []).filter((t) => !edited.includes(t));
  return (
    <ConfirmDialog
      open={id !== null}
      title={`Discard ${id ?? ""}?`}
      consequence="This goes, and can't be brought back. Screenshots stay in the repository."
      action={`Discard ${id ?? ""}`}
      destructive
      busy={discard.isPending ? "Discarding…" : null}
      blocked={
        query.isError
          ? `Couldn't read it: ${query.error.message}`
          : feature === undefined || query.isFetching
            ? "Reading what goes…"
            : feature.discard_blocked
      }
      onCancel={close}
      onConfirm={() => {
        discard.mutate(edited);
      }}
    >
      <div className="mt-4 flex flex-col gap-3 text-sm">
        {query.isError ? (
          <p role="alert" className="break-words text-danger">
            Couldn't read what goes: {query.error.message}
          </p>
        ) : feature === undefined ? (
          <p className="text-ink-muted">Reading what goes…</p>
        ) : (
          <>
            <ul aria-label="What goes" className="flex flex-col gap-1">
              <Gone id={feature.id} title={feature.title ?? "Its brief"} />
              {others.map((ticket) => (
                <Gone key={ticket} id={ticket} title={titleOf(ticket)} />
              ))}
            </ul>
            {edited.length > 0 ? (
              <div>
                <p className="font-semibold">You changed these drafts:</p>
                <ul aria-label="Edited drafts" className="flex flex-col gap-1">
                  {edited.map((ticket) => (
                    <Gone
                      key={ticket}
                      id={ticket}
                      title={titleOf(ticket)}
                      edited
                    />
                  ))}
                </ul>
              </div>
            ) : null}
            {feature.discard_blocked ? (
              <p className="break-words">{feature.discard_blocked}</p>
            ) : null}
          </>
        )}
        {discard.isError ? (
          <p role="alert" className="break-words text-danger">
            Nothing was discarded: {discard.error.message}
          </p>
        ) : null}
      </div>
    </ConfirmDialog>
  );
}

function Gone({
  id,
  title,
  edited = false,
}: {
  id: string;
  title: string;
  edited?: boolean;
}) {
  const Icon = edited ? Pencil : Trash2;
  return (
    <li className="flex items-start gap-2">
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-ink-muted" />
      <span className="font-mono text-xs leading-5">{id}</span>
      <span className="min-w-0 break-words">{title}</span>
    </li>
  );
}
